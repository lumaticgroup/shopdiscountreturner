"""Import stocked variants from a public Shopify collection feed."""

import asyncio
import json
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from scraper.models import ScrapedProduct

from . import HTTPListingStore, ListingPage, _get_listing, absolute_url, discount_prices


_MARKET_CURRENCY = re.compile(r'Shopify\.currency\s*=\s*\{[^}]*"active"\s*:\s*"([A-Z]{3})"')
_HANDLE = re.compile(r"[a-z0-9][a-z0-9-]*")
_PAGE_SIZE = 50


class ShopifyCollectionStore(HTTPListingStore):
    batch_size = _PAGE_SIZE
    country = None
    preserve_variant_ids = False
    product_departments = False

    @property
    def request_delay(self):
        return 4 if self.batch_size == 250 else super().request_delay

    @property
    def request_headers(self):
        return {} if self.batch_size == 250 else super().request_headers

    @property
    def storefronts(self):
        return list(self._storefronts)

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        # Preserve the bounded catalogue window while reducing requests per collection.
        pages = (max_pages_per_category * _PAGE_SIZE + self.batch_size - 1) // self.batch_size
        return await super().scrape(storefront_code, max_pages_per_category=pages,
                                    concurrency=concurrency, dry_run=dry_run)

    async def prepare(self, client, sf):
        for i, (_, path) in enumerate(sf.listings):
            if i and self.batch_size == 250:
                await asyncio.sleep(self.request_delay)
            collection = urlsplit(path).path.removesuffix("/products.json")
            if self.country:
                collection += "?" + urlencode({"country": self.country})
            response = await _get_listing(client, urljoin(sf.base_url, collection))
            currency = _MARKET_CURRENCY.search(response.text)
            if response.url.host != urlsplit(sf.base_url).hostname or not currency or currency[1] != sf.currency:
                raise ValueError(f"{sf.code}: unexpected collection market")

        if self.batch_size == 250:
            await asyncio.sleep(self.request_delay)

    def parse_page(self, html, sf, url):
        payload = json.loads(html)
        items = payload.get("products") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError(f"{sf.code}: missing Shopify collection products")

        products, raw_ids = [], set()
        category_names = {}
        departments = set()
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int):
                continue
            product_id = str(item["id"])
            if not self.preserve_variant_ids:
                raw_ids.add(product_id)
            handle, name = item.get("handle"), item.get("title")
            if not isinstance(handle, str) or not _HANDLE.fullmatch(handle) or not name:
                continue
            product_type = item.get("product_type")
            if self.product_departments:
                # Keep filters available even when today's prices don't qualify.
                product_type = " ".join(product_type.split()) if isinstance(product_type, str) else ""
                if not 0 < len(product_type) <= 80:
                    product_type = "Other"
                departments.add(product_type)
            choices = []
            for variant in item.get("variants") or []:
                if not isinstance(variant, dict) or not isinstance(variant.get("id"), int):
                    continue
                if self.preserve_variant_ids:
                    if self.snapshot and (not isinstance(variant.get("available"), bool)
                                          or "price" not in variant or "compare_at_price" not in variant):
                        raise ValueError(f"{sf.code}: incomplete variant data")
                    raw_ids.add(str(variant["id"]))
                if variant.get("available") is not True:
                    continue
                prices = discount_prices(variant.get("price"), variant.get("compare_at_price"))
                if prices:
                    choices.append((variant, prices))
            if not choices:
                continue

            variant, (sale, original, pct) = max(choices, key=lambda choice: (choice[1][2], -choice[1][0]))
            if self.preserve_variant_ids:
                product_id = str(variant["id"])
            variant_name = variant.get("title")
            if variant_name and variant_name != "Default Title":
                name = f"{name} · {variant_name}"
            image = variant.get("featured_image") or next(iter(item.get("images") or []), None)
            products.append(ScrapedProduct(
                product_id=product_id, storefront=sf.code, name=name[:200],
                url=f"{sf.base_url}/products/{handle}?variant={variant['id']}",
                brand=item.get("vendor"), price=sale, original_price=original, discount_pct=pct,
                image_url=absolute_url(image.get("src") if isinstance(image, dict) else None, sf.base_url),
                currency=sf.currency,
            ))
            if isinstance(product_type, str):
                category_names[product_id] = product_type

        location = urlsplit(url)
        page = int(parse_qs(location.query).get("page", ["1"])[0])
        next_url = None
        if len(items) == self.batch_size:
            query = urlencode({**parse_qs(location.query), "limit": self.batch_size, "page": page + 1}, doseq=True)
            next_url = location._replace(query=query).geturl()
        return ListingPage(products, raw_ids, next_url, category_names, departments)

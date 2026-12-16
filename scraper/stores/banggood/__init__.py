"""Banggood FlashDeals using the shared configured HTML flow."""

from .._browser.configured import ConfiguredBrowserStore
from .._http.configured import CSSListingConfig
from .storefronts import STOREFRONTS


class BanggoodStore(ConfiguredBrowserStore):
    code = "banggood"
    display_name = "Banggood"
    _storefronts = tuple(STOREFRONTS.values())

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        from .._http.market_deals import collect, enabled
        if storefront_code == "banggood_global" and max_pages_per_category > 0 and enabled(storefront_code):
            return await collect(STOREFRONTS[storefront_code], dry_run=dry_run)
        return await super().scrape(storefront_code, max_pages_per_category=max_pages_per_category,
                                    concurrency=concurrency, dry_run=dry_run)

    _configs = {
        "banggood_global": CSSListingConfig(
            card_selector=".flash-main .list .item[data-spm-data]",
            product_id_pattern=r"-p-(\d+)\.html",
            name_selector=".info .text",
            url_selector=".info[href]",
            image_selector=".img-wrap img",
            price_selector=".p-line",
            original_price_selector=".s-line .p",
        ),
    }


store = BanggoodStore()

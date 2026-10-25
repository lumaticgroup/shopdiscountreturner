"""Banggood FlashDeals using the shared configured HTML flow."""

from .._browser.configured import ConfiguredBrowserStore
from .._http.configured import CSSListingConfig
from .storefronts import STOREFRONTS


class BanggoodStore(ConfiguredBrowserStore):
    code = "banggood"
    display_name = "Banggood"
    _storefronts = tuple(STOREFRONTS.values())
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

"""Ounass UAE sale listings using the shared configured HTML flow."""

from .._http.configured import CSSListingConfig, ConfiguredHTMLStore
from .storefronts import STOREFRONTS


class OunassStore(ConfiguredHTMLStore):
    code = "ounass"
    display_name = "Ounass"
    _storefronts = tuple(STOREFRONTS.values())
    _configs = {
        "ounass_uae": CSSListingConfig(
            card_selector="ul.PLPDesktop-grid > li.StyleColorListItem",
            product_id_attr="id",
            name_selector=".StyleColorListItem-name",
            url_selector="a[href]",
            image_selector=".StyleColorListItem-thumbnail",
            price_selector=".StyleColorListItem-price",
            original_price_selector=".StyleColorListItem-slashedPrice",
            brand_selector=".StyleColorListItem-designer",
        ),
    }


store = OunassStore()

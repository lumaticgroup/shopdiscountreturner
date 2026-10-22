"""Level Shoes UAE footwear listings, using public server-rendered JSON."""

from .._http import HTTPListingStore
from .api import parse_listing
from .storefronts import STOREFRONTS


class LevelShoesStore(HTTPListingStore):
    code = "levelshoes"
    display_name = "Level Shoes"

    @property
    def storefronts(self):
        return list(STOREFRONTS.values())

    parse_page = staticmethod(parse_listing)


store = LevelShoesStore()

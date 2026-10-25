"""LC Waikiki Turkey listing plus product-detail price enrichment."""

from .._http.detail import DetailEnrichedHTTPStore
from scraper.base import Storefront
from .api import parse_detail, parse_listing
from .storefronts import STOREFRONTS


class LCWaikikiStore(DetailEnrichedHTTPStore):
    code = "lcwaikiki"
    display_name = "LC Waikiki"
    _storefronts = tuple(STOREFRONTS.values())

    def parse_listing(self, html, sf, url):
        return parse_listing(html, sf, url)

    def parse_detail(self, html, sf, ref):
        return parse_detail(html, sf, ref)


store = LCWaikikiStore()

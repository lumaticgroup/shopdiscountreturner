"""Selected Noon UAE offers with seller-specific purchase links."""

import re
from urllib.parse import parse_qs, urlsplit

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class NoonStore(DealOasisStore):
    code = "noon"
    display_name = "Noon"
    listing_path = "/noon-deals-uae"
    _market = Storefront(code="noon_uae", display_name="Noon UAE", store_code=code, currency="AED")

    def product_id(self, url):
        try:
            link = urlsplit(url)
        except ValueError:
            return None
        if link.scheme != "https" or link.netloc != "www.noon.com" or link.fragment:
            return None
        match = re.fullmatch(r"/uae-en/[a-z0-9-]+/([NZ][A-Z0-9]+)/p/", link.path)
        sellers = parse_qs(link.query, keep_blank_values=True).get("o", [])
        if not match or len(sellers) != 1 or not re.fullmatch(r"[a-z0-9-]{1,100}", sellers[0]):
            return None
        return f"{match[1]}:{sellers[0]}"


store = NoonStore()

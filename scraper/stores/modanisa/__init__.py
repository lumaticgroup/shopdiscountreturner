"""Modanisa listings with an explicit shipping country per scrape session."""

from .._http import HTTPListingStore
from .api import parse_listing
from .storefronts import STOREFRONTS


class ModanisaStore(HTTPListingStore):
    code = "modanisa"
    display_name = "Modanisa"

    @property
    def storefronts(self):
        return list(STOREFRONTS.values())

    async def prepare(self, client, sf):
        response = await client.get(sf.base_url + "/en/")
        response.raise_for_status()
        # Same form used by the site's public Shipping To selector. Cookies
        # stay in this scrape's client and cannot leak between storefronts.
        response = await client.post(
            sf.base_url + "/en/api/change_shipping_country.php",
            data={"shipping_country": sf.country_id},
        )
        response.raise_for_status()

    parse_page = staticmethod(parse_listing)


store = ModanisaStore()

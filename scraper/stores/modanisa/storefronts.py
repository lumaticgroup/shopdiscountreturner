from dataclasses import dataclass

from .._http import HTTPStorefront


@dataclass(frozen=True)
class ModanisaStorefront(HTTPStorefront):
    country_id: str
    price_currency: str


STOREFRONTS = {
    "modanisa_tr": ModanisaStorefront(
        code="modanisa_tr", display_name="Modanisa Turkey", currency="TL",
        store_code="modanisa", base_url="https://www.modanisa.com",
        listings=(("Outlet", "/outlet-12.list"),),
        country_id="1", price_currency="TRY",
    ),
    # Modanisa's own country selector quotes UAE orders in USD, not AED.
    "modanisa_uae": ModanisaStorefront(
        code="modanisa_uae", display_name="Modanisa UAE", currency="USD",
        store_code="modanisa", base_url="https://www.modanisa.com",
        listings=(("Outlet", "/en/flash-deals-12.list"),),
        country_id="22", price_currency="USD",
    ),
}

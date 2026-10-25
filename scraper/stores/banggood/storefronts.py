from .._http import HTTPStorefront


STOREFRONTS = {
    "banggood_global": HTTPStorefront(
        code="banggood_global",
        display_name="Banggood Global",
        currency="USD",
        store_code="banggood",
        base_url="https://www.banggood.com",
        listings=(("Flash Deals", "/Flashdeals.html"),),
    ),
}

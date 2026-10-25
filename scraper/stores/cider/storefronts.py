from .._http import HTTPStorefront


STOREFRONTS = {
    "cider_global": HTTPStorefront(
        code="cider_global",
        display_name="Cider Global",
        currency="USD",
        store_code="cider",
        base_url="https://www.shopcider.com",
        listings=(("Sale", "/collection/sale"),),
    ),
}

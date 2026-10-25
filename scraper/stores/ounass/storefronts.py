from .._http import HTTPStorefront


STOREFRONTS = {
    "ounass_uae": HTTPStorefront(
        code="ounass_uae",
        display_name="Ounass UAE",
        currency="AED",
        store_code="ounass",
        base_url="https://www.ounass.ae",
        listings=(("Sale", "/curated-for-all/sale"),),
    ),
}

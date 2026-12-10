from .._http import HTTPStorefront


STOREFRONTS = {
    "amazon_ae": HTTPStorefront(
        code="amazon_ae",
        display_name="Amazon UAE",
        currency="AED",
        store_code="amazon",
        base_url="https://www.amazon.ae",
        listings=(("Today's Deals", "/gp/goldbox"),),
    ),
    "amazon_sa": HTTPStorefront(
        code="amazon_sa",
        display_name="Amazon Saudi Arabia",
        currency="SAR",
        store_code="amazon",
        base_url="https://www.amazon.sa",
        listings=(("Today's Deals", "/gp/goldbox"),),
    ),
    "amazon_tr": HTTPStorefront(
        code="amazon_tr",
        display_name="Amazon Turkey",
        currency="TRY",
        store_code="amazon",
        base_url="https://www.amazon.com.tr",
        listings=(("Günün Fırsatları", "/gp/goldbox"),),
    ),
}

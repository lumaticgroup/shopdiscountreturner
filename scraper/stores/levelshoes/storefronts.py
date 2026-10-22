from .._http import HTTPStorefront

STOREFRONTS = {
    "levelshoes_uae": HTTPStorefront(
        code="levelshoes_uae", display_name="Level Shoes UAE", currency="AED",
        store_code="levelshoes", base_url="https://www.levelshoes.com",
        listings=(("Women Shoes", "/women/shoes"), ("Men Shoes", "/men/shoes"),
                  ("Kids Shoes", "/kids/shoes")),
    ),
}

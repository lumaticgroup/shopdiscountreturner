from .._http import HTTPStorefront


STOREFRONTS = {
    "lcwaikiki_tr": HTTPStorefront(
        code="lcwaikiki_tr",
        display_name="LC Waikiki Turkey",
        currency="TRY",
        store_code="lcwaikiki",
        base_url="https://www.lcw.com",
        listings=((
            "Women's Outlet",
            "/outlet/kadin-giyim-t-10",
        ),),
    ),
}

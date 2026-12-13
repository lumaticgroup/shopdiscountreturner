from scraper.stores.brandsforless import store


def test_brandsforless_requires_a_uae_product_link():
    url = "https://www.brandsforless.com/en-ae/women-textured-trench-coat-black/2059278/p/"
    assert store.product_id(url) == "2059278"
    for old, new in [("en-ae", "en-sa"), ("www.brandsforless.com", "example.com"),
                     ("2059278", "x"), ("/p/", "/c/")]:
        assert store.product_id(url.replace(old, new)) is None


def test_brandsforless_categories_prioritize_the_main_item():
    assert store.category("Raincoat with small bag", "Fashion") == "Clothing"
    assert store.category("Shoulder Bag", "Fashion") == "Bags & Accessories"
    assert store.category("Steel Watch", "Fashion") == "Watches"
    assert store.category("Shoe storage bag", "Home") == "Home"

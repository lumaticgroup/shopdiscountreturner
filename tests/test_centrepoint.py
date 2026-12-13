from scraper.stores.centrepoint import store


def test_centrepoint_preserves_variant_and_requires_uae_product_link():
    url = "https://www.centrepointstores.com/ae/en/buy-sports-shoes/p/150377-BBKblack"
    assert store.product_id(url) == "150377-BBKblack"
    for old, new in [("/ae/", "/sa/"), ("www.centrepointstores.com", "example.com"),
                     ("/p/", "/c/"), ("150377-BBKblack", "150377?redirect=elsewhere")]:
        assert store.product_id(url.replace(old, new)) is None


def test_centrepoint_splits_fashion_and_retains_other_categories():
    assert store.category("Women's 40mm Watch", "Fashion") == "Watches"
    assert store.category("Men's Sports Shoes", "Fashion") == "Footwear"
    assert store.category("Wideleg Embellished Trousers", "Fashion") == "Clothing"
    assert store.category("Shoe rack", "Home") == "Home"
    assert store.category("Crossbody bag", "Fashion") == "Fashion"

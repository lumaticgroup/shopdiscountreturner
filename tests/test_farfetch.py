from scraper.stores.farfetch import store


def test_farfetch_requires_a_uae_product():
    url = "https://www.farfetch.com/ae/shopping/women/diesel-play-shoulder-bag-item-29552224.aspx"
    assert store.product_id(url) == "29552224"
    for old, new in [("/ae/", "/us/"), ("www.farfetch.com", "example.com"),
                     ("-item-", "-category-"), ("29552224", "invalid")]:
        assert store.product_id(url.replace(old, new)) is None


def test_farfetch_splits_fashion_only():
    assert store.category("Karl Lagerfeld Kapri sneakers", "Fashion") == "Footwear"
    assert store.category("Diesel Play shoulder bag", "Fashion") == "Accessories"
    assert store.category("Belted jacket", "Fashion") == "Clothing"
    assert store.category("Helmet", "Sports") == "Sports"

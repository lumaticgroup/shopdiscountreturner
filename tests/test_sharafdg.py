from scraper.stores.sharafdg import store


def test_sharafdg_uses_uae_product_slug_including_model():
    url = "https://uae.sharafdg.com/product/xiaomi-vacuum-cleaner-f205/"
    assert store.product_id(url) == "xiaomi-vacuum-cleaner-f205"
    assert store.product_id(url.replace("f205", "f203")) == "xiaomi-vacuum-cleaner-f203"
    assert store.product_id(url.replace("uae.", "oman.")) is None
    assert store.product_id(url.replace("/product/", "/category/")) is None
    assert store.product_id(url + "?redirect=other") is None

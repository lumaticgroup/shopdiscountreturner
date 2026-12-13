from scraper.stores.sssports import store


def test_uae_link_retains_colour_variant():
    url = "https://en-ae.sssports.com/asics-running-shoes/AS1011C127-402.html"
    assert store.product_id(url) == "AS1011C127-402"
    assert store.product_id(url.replace("402", "101")) == "AS1011C127-101"
    assert store.product_id(url.replace("en-ae", "en-sa")) is None
    assert store.product_id(url.replace("sssports.com", "example.com")) is None
    assert store.product_id(url + "?redirect=other") is None


def test_sports_categories():
    assert store.category("Running Shoes Blue", "Fashion") == "Footwear"
    assert store.category("Training T-Shirt", "Fashion") == "Clothing"
    assert store.category("Running Cap", "Fashion") == "Accessories"
    assert store.category("Bottle", "General") == "General"

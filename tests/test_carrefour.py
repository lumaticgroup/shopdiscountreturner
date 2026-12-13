from scraper.stores.carrefour import store


def test_carrefour_requires_uae_product_and_retains_numeric_id():
    url = "https://www.carrefouruae.com/mafuae/en/earbuds/jbl-blue/p/2229851"
    assert store.product_id(url) == "2229851"
    assert store.product_id(url.replace("earbuds/", "")) == "2229851"
    assert store.product_id(url.replace("mafuae", "mafksa")) is None
    assert store.product_id(url.replace("/p/", "/c/")) is None
    assert store.product_id(url.replace("2229851", "invalid")) is None


def test_carrefour_corrects_broad_publisher_categories():
    assert store.category("Explorer Eau de Parfum", "Fashion") == "Fragrances"
    assert store.category("Vitamin D-3 Softgels", "Sports") == "Supplements"
    assert store.category("Face Wash", "Supermarkets") == "Skin Care"
    assert store.category("Earbuds", "Electronics") == "Electronics"

import pytest

from scraper.stores.noon import store


BASE = "https://www.noon.com/uae-en/gaming-monitor/N40754693A/p/"


def test_noon_keeps_offers_for_different_sellers_separate():
    assert store.product_id(BASE + "?o=seller-1&pcl=listing") == "N40754693A:seller-1"
    assert store.product_id(BASE + "?o=seller-2") == "N40754693A:seller-2"


@pytest.mark.parametrize("url", [
    BASE, BASE + "?o=", BASE + "?o=first&o=second",
    BASE.replace("uae-en", "saudi-en") + "?o=first",
    BASE.replace("www.noon.com", "another.example") + "?o=first",
    BASE.replace("/p/", "/") + "?o=first",
])
def test_noon_requires_a_uae_product_and_one_offer(url):
    assert store.product_id(url) is None

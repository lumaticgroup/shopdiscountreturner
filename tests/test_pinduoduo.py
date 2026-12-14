import json
from dataclasses import asdict

import pytest

import config
from formatters import format_channel_caption, format_product
from scraper.stores.pinduoduo import parse_page


def listing(**changes):
    row = {"goods_id": 42, "goods_name": "运动鞋", "group": {"price": 650, "customer_num": 2},
           "market_price": 9999, "normal_price": 1000, "is_app": 0, "is_assist": 0,
           "link_url": "goods.html?goods_id=42&extra=tracking", **changes}
    state = {"stores": {"store": {"mainListProps": {"goodsList": [{"data": row}]}}}}
    return ('<div><div><span>运动鞋</span></div><div>6.5</div></div>'
            f'<script>window.rawData={json.dumps(state)};</script>')


def test_pair_price_is_compared_to_solo_price_and_disclosed(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    category, product = parse_page(listing())["42"]
    assert category == "Fashion"
    assert (product.price, product.original_price, product.discount_pct) == (6.5, 10, 35)
    assert product.url.endswith("goods_id=42")
    assert "خرید دونفره" in format_product(asdict(product))
    assert "Two-person group" in format_channel_caption(asdict(product), "Pinduoduo", "en")
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 36)
    assert parse_page(listing())["42"][1] is None


@pytest.mark.parametrize("changes", [
    {"is_app": 1}, {"is_assist": 1}, {"normal_price": None}, {"link_url": "goods.html?goods_id=43"},
    {"group": {"price": 650, "customer_num": 3}}, {"group": {"price": 600, "customer_num": 2}},
])
def test_unverified_group_listing_is_rejected(changes):
    with pytest.raises(ValueError):
        parse_page(listing(**changes))

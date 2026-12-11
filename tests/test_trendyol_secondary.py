import json
from datetime import datetime, timedelta, timezone

import config
import db
from scraper.stores.trendyol.indirim import parse_editor_offers


def test_active_secondary_offers_are_scoped_checked_and_expire(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "offers.db"))
    db.init_db()
    now = datetime.now(timezone.utc)
    row = dict(id="123", kaynak="TRENDYOL", magazaKodu="TRENDYOL", name="Mask", categoryName="Beauty",
               url="www.trendyol.com/brand/name-p-123?merchantId=1234", fiyatKaynagi="NORMAL",
               indirimDurumu="DEVAM", guncelFiyat=40, yeniFiyat=40, eskiFiyat=110, originalPrice=100,
               durumKontrolTarihi=now.isoformat())

    def parse(**changes):
        snapshot = {"liste": [dict(row, **changes)], "guncelleme": now.isoformat()}
        page = {"result": {"serverData": {"veri": snapshot}}, "path": "/editorun-secimleri/"}
        return parse_editor_offers('<script id="gatsby-script-loader">window.pageData='
                                   + json.dumps(page) + ';</script>', now)

    product, name, expires = parse()["123"]
    assert product.original_price == 100 and product.discount_pct == 60
    assert not parse(indirimDurumu="SONA_ERDI")
    assert not parse(fiyatKaynagi="TY_PLUS")
    assert not parse(originalPrice=55)
    assert not parse(url="www.trendyol.com/brand/name-p-124")
    assert not parse(durumKontrolTarihi=(now - timedelta(days=2)).isoformat())
    sf = product.storefront
    product.category_id = db.upsert_category(sf, name, "beauty", name, 0, None)
    db.upsert_products([product], snapshot_store=sf, expirations={"123": expires})
    assert db.top_discounts(sf)[0]["product_id"] == "123"
    db.upsert_products([], snapshot_store=sf, expirations={})
    assert not db.top_discounts(sf)
    assert not db.search_products(sf, "Mask")
    assert not db.count_products_in_category(product.category_id)
    db.upsert_products([product], snapshot_store=sf, expirations={"123": int(now.timestamp())-5})
    assert not db.top_discounts(sf)
    db.upsert_products([product])
    assert db.top_discounts(sf)

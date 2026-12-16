"""
Shein store module. Owns the `shein_tr` (Turkey/TL) and `shein_uae`
(UAE/AED via ar.shein.com + currency cookie) storefronts. Flow class:
risk-control-gated, no callable public API — we warm a Playwright browser
context and extract the SSR goods state from listing-page navigations.
See api.py, categories.py.
"""

import asyncio
import logging
import random
import time

import httpx

import db
from scraper.base import Storefront, StoreScraper
from scraper.categories import is_outlet_category, persist_tree

from . import api
from . import categories as cat_mod
from .storefronts import STOREFRONTS as _SHEIN_STOREFRONTS

logger = logging.getLogger("scraper.shein")

# Pause between category listings. The per-page politeness delay (1.5–3s in
# BrowserSession) is not enough at the category boundary: empirically, five
# quick Flash Sale pages followed by back-to-back category navigations put
# the session straight into /risk/action/limit. Categories are where Shein's
# scoring bites, so give each transition a human-scale gap.
_CATEGORY_DELAY_RANGE = (8.0, 15.0)


async def turkey_suspended():
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get("https://tr.shein.com/cart")
        response.raise_for_status()
        return "geçici olarak durdurulmuştur" in response.text


class SheinStore(StoreScraper):
    code = "shein"
    display_name = "Shein"

    @property
    def storefronts(self) -> list[Storefront]:
        return list(_SHEIN_STOREFRONTS.values())

    async def scrape(
        self,
        storefront_code: str,
        *,
        max_pages_per_category: int,
        concurrency: int,
        dry_run: bool = False,
    ) -> dict:
        sf = _SHEIN_STOREFRONTS[storefront_code]
        logger.info(
            "Starting scrape for %s (%s, currency cookie %s)",
            sf.display_name, sf.base_url, sf.currency_cookie,
        )

        from .._browser import BrowserSession, EdgeBlocked

        if max_pages_per_category < 1:
            return {"categories": 0, "products": 0, "dry_run": dry_run}
        if sf.code == "shein_tr" and await turkey_suspended():
            if not dry_run:
                db.upsert_products([], snapshot_store=sf.code, expirations={})
            return {"categories": 0, "products": 0, "error": "sales_suspended", "dry_run": dry_run}
        all_products = {}
        challenged = False
        listings: list = []
        async with BrowserSession(concurrency=concurrency) as session:
            try:
                await session.warm(sf.code, sf.base_url + "/", cookies=sf.cookies())
            except EdgeBlocked as e:
                logger.warning("Shein edge-blocked this network: %s", e)
                return {
                    "categories": 0,
                    "products": 0,
                    "dry_run": dry_run,
                    "error": "edge_blocked",
                }

            # Pinned listings + homepage-discovered department categories.
            # discover_categories keeps pinned entries first, which matters:
            # category pages are gated harder, and one risk challenge burns
            # the context — the guaranteed listings must already be done.
            listings, featured = await cat_mod.discover_home(session, sf)
            # Home tiles can still carry a real price pair when department pages
            # are unavailable. Never let this subset replace a full catalogue.
            for item in featured:
                if not str(item.get("goods_id", "")).isdecimal():
                    continue
                product = api._to_product(item, sf)
                if product:
                    all_products[(sf.code, product.product_id)] = product
            if all_products and not dry_run:
                featured_id = db.upsert_category(sf.code, "Featured", "featured", "Featured", 0, None)
                for product in all_products.values():
                    product.category_id = featured_id

            cat_id_map: dict[str, Optional[int]] = {}
            if not dry_run:
                persist_tree(db, listings)
                stored = db.list_top_categories(sf.code)
                cat_id_map = {row["breadcrumb"]: row["id"] for row in stored}

            # Resume support: a rate-limited run rarely gets through all
            # ~28 categories, and restarting from the top every time means
            # the tail never gets scraped. Keep pinned listings first
            # (guaranteed baseline), but rotate the discovered categories to
            # start where the previous run was cut off.
            n_pinned = len(cat_mod.LISTINGS)
            pinned, discovered = listings[:n_pinned], listings[n_pinned:]
            cursor = db.get_scrape_cursor(sf.code) if not dry_run else None
            if cursor:
                idx = next(
                    (i for i, c in enumerate(discovered)
                     if c.breadcrumb == cursor), None,
                )
                if idx:
                    discovered = discovered[idx:] + discovered[:idx]
                    logger.info(
                        "%s: resuming discovered categories at %r "
                        "(%d rotated behind)", sf.code, cursor, idx,
                    )
            ordered = pinned + discovered

            for i, cat in enumerate(ordered):
                if i > 0:
                    # Human-scale pause between listings — see
                    # _CATEGORY_DELAY_RANGE.
                    await asyncio.sleep(random.uniform(*_CATEGORY_DELAY_RANGE))
                try:
                    products = await api.fetch_listing(
                        session, sf, cat.listing_path, cat.breadcrumb,
                        max_pages=max_pages_per_category,
                    )
                except api.RiskChallenged as e:
                    # One challenge means the whole context is burned for
                    # this run — stop here, keep whatever we gathered, and
                    # remember where to pick up next run.
                    logger.warning(
                        "Risk challenge at %r — stopping storefront: %s",
                        cat.breadcrumb, e,
                    )
                    challenged = True
                    # Only discovered categories are worth a cursor —
                    # pinned listings run first every run regardless.
                    if not dry_run and any(
                        c.breadcrumb == cat.breadcrumb for c in discovered
                    ):
                        db.set_scrape_cursor(sf.code, cat.breadcrumb)
                    break

                stored_id = cat_id_map.get(cat.breadcrumb)
                outlet = is_outlet_category(cat.name, cat.listing_path)
                for p in products:
                    p.category_id = stored_id
                    if outlet:
                        p.is_outlet = True
                    all_products[(p.storefront, p.product_id)] = p

            if not challenged and not dry_run:
                # Full clean pass — next run starts from the top again.
                db.set_scrape_cursor(sf.code, None)

        products_list = list(all_products.values())
        logger.info("Scrape done: %d unique discounted products", len(products_list))

        if not dry_run and products_list:
            expiry = int(time.time()) + 86400
            db.upsert_products(products_list, expirations={p.product_id: expiry for p in products_list})

        summary = {
            "categories": len(listings),
            "featured_items": len(featured),
            "products": len(products_list),
            "dry_run": dry_run,
        }
        if challenged:
            summary["error"] = "risk_challenge"
        return summary


store = SheinStore()

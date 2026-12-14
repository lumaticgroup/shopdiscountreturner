"""SHEIN home page categories and featured prices, read in a single navigation."""

import logging

from scraper import models
from scraper.categories import slugify

from .._browser import BrowserSession
from .storefronts import SheinStorefront

logger = logging.getLogger("scraper.shein")

# (display name, path) — identical across regional hosts. Tier 1: always
# scraped, and first, so a category-page challenge can't cost us these.
LISTINGS: list[tuple[str, str]] = [
    ("Flash Sale", "/flash-sale.html"),
    ("Daily New", "/daily-new.html"),
]

# Harvest `/<Name>-c-<id>.html` links from the homepage's category strip.
# Name comes from the URL slug — the anchor text is often an <img> alt or
# localised label, while the slug is stable English.
DISCOVER_JS = """
() => {
  const seen = new Set();
  const out = [];
  for (const a of document.querySelectorAll('a[href]')) {
    const href = a.getAttribute('href') || '';
    const m = href.match(/^\\/?([A-Za-z0-9,-]+)-c-(\\d+)\\.html/);
    if (!m) continue;
    const path = '/' + m[1] + '-c-' + m[2] + '.html';
    if (seen.has(path)) continue;
    seen.add(path);
    const name = m[1].replace(/,/g, '').replace(/-+/g, ' ').trim();
    out.push({ name, path });
  }
  const featured = [];
  function collect(node, depth) {
    if (!node || typeof node !== 'object' || depth > 12) return;
    for (const [key, value] of Object.entries(node)) {
      if ((key === 'productsV2' || key === 'flashProductsV2') && Array.isArray(value)) {
        for (const item of value) {
          if (!item || !item.goods_id) continue;
          const {goods_id, goods_name, goods_img, cat_id, retailPrice, salePrice, isSoldOut, stock} = item;
          featured.push({goods_id, goods_name, goods_img, cat_id, retailPrice, salePrice, isSoldOut, stock});
        }
      } else {
        collect(value, depth + 1);
      }
    }
  }
  collect(window.gbRawData?.content, 0);
  return {links: out, featured};
}
"""


def top_level_categories(sf: SheinStorefront) -> list[models.ScrapedCategory]:
    """Tier-1 pinned listings only — the no-network fallback."""
    return [
        _category(sf, name, path)
        for name, path in LISTINGS
    ]


async def discover_home(
    session: BrowserSession, sf: SheinStorefront,
) -> tuple[list[models.ScrapedCategory], list[dict]]:
    """
    Pinned listings + every category link the homepage renders. Best-effort:
    on any discovery failure we fall back to the pinned listings alone.
    """
    cats = top_level_categories(sf)
    known_paths = {c.listing_path for c in cats}

    try:
        final_url, payload = await session.goto_and_extract(
            sf.code, sf.base_url + "/", DISCOVER_JS, settle_ms=6000,
        )
    except Exception:
        logger.exception("%s: category discovery crashed — pinned only", sf.code)
        return cats, []
    if not isinstance(payload, dict) or not final_url.startswith(sf.base_url + "/") or "/risk/" in final_url:
        logger.warning(
            "%s: no category links discovered (landed %s) — pinned only",
            sf.code, final_url,
        )
        return cats, []

    for link in payload["links"]:
        name, path = link.get("name"), link.get("path")
        if not name or not path or path in known_paths:
            continue
        known_paths.add(path)
        cats.append(_category(sf, name, path))

    logger.info(
        "%s: %d listings (%d pinned + %d discovered categories)",
        sf.code, len(cats), len(LISTINGS), len(cats) - len(LISTINGS),
    )
    return cats, payload["featured"]


def _category(
    sf: SheinStorefront, name: str, path: str,
) -> models.ScrapedCategory:
    return models.ScrapedCategory(
        storefront=sf.code,
        name=name,
        slug=slugify(name),
        breadcrumb=name,
        depth=0,
        parent_breadcrumb=None,
        listing_path=path,
    )

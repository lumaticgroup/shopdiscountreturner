# discount bot

Telegram bot that scrapes discounted products across
Turkey, UAE and Saudi storefronts, and custom dynamic stores,
categorises them, and serves them back through an interactive inline-button UI.
A daily digest fires at 09:00 UTC by default, and an auto-publishing firehose posts deals to a Telegram channel.

Storage is SQLite. The `db/` package is a facade — ready to swap for Turso (libsql) without touching the bot.

## Architecture

```
shopdiscountreturner/
├── bot.py                    # Pure Telegram bot handlers, admin menu + jobs
├── config.py                 # env vars & admin config
├── formatters.py             # MarkdownV2 rendering + escaping (single choke point)
├── channel.py                # Channel firehose poster (≥35% off)
├── env_stores.py             # Parses STORE_* env dynamic store definitions
├── db/
│   ├── __init__.py           # facade — swap here for Turso later
│   ├── sqlite_backend.py
│   └── schema.sql            # single source of truth
├── scraper/
│   ├── __init__.py           # scrape_storefront(code) entry
│   ├── categories.py         # top-level category discovery
│   ├── models.py             # Product, Category models
│   └── stores/               # Store plugins; shared _browser, _http and _generic flows
├── scripts/inspect_page.py   # diagnostic
├── tests/
│   ├── test_formatters.py
│   ├── test_shein_api.py
│   ├── test_http_stores.py   # New store parsing, pagination and persistence
│   └── test_store_flows.py   # Store selection, jobs, channel posting and reloads
└── requirements.txt
```

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

cp .env.example .env
# edit .env: paste your BotFather token into TELEGRAM_BOT_TOKEN
```

## Running

```bash
# 1. Diagnostic (optional): confirm we can reach a storefront
python -m scripts.inspect_page --storefront trendyol_tr

# 2. First scrape (writes to discounts.db)
python -m scraper --storefront trendyol_tr
python -m scraper --storefront trendyol_uae
python -m scraper --storefront modanisa_uae --max-pages 2
python -m scraper --storefront levelshoes_uae --max-pages 2

# 3. Start the Telegram Bot
python bot.py
```

## In Telegram

### User Commands

| Command | What it does |
|---|---|
| `/start` | Interactive welcome menu & deal browser |
| `/storefront` | Pick any registered storefront from the table below |
| `/categories` | Tap through the category tree; paginated results |
| `/top` | Top 20 available deals by discount |
| `/outlet` | Outlet / clearance items only |
| `/search <term>` | Match name or brand. The Search button accepts your next message. |
| `/discounts` | Force a fresh scrape now (rate-limited) |
| `/subscribe` / `/unsubscribe` | Daily digest, also available under Settings |

### Admin Commands

| Command | What it does |
|---|---|
| `/admin` | Interactive admin panel (Store management, scrapers reload, channel publishing) |
| `/addstore <json>` | Add or update a dynamic store scraper directly in chat |
| `/delstore <code>` | Open the confirmation to delete a dynamic store scraper |
| `/sample_store` | Show copy-pasteable JSON configuration templates for API and Header scrapers |
| `/publish` | Flush pending deals (≥35%) to the configured Telegram channel |
| `/admin_login <pwd>` | Authenticate as admin via chat password |

## Dynamic Store Configuration

You can add custom stores without writing new Python code:
1. In chat using `/addstore <JSON>` (see `/sample_store` for templates).
2. In `.env` with variables named `STORE_<NAME>`.

## Built-in storefronts

| Store | Codes / currencies | Scrape source |
|---|---|---|
| Gap | `gap_uae` AED | Official UAE sale page, with prices and stock checked by colour |
| Farfetch | `farfetch_uae` AED | Selected UAE offers published by DealOasis |
| LightInTheBox | `lightinthebox_global` USD | Official listings, up to six price and stock checks per department per refresh |
| ACE | `ace_uae` AED | Official sale collections with product-page price and stock checks |
| Carrefour | `carrefour_uae` AED | Selected UAE offers published by DealOasis |
| Sharaf DG | `sharafdg_uae` AED | Selected UAE offers published by DealOasis |
| Sun & Sand Sports | `sssports_uae` AED | Selected UAE offers published by DealOasis |
| Brands For Less | `brandsforless_uae` AED | Selected UAE offers published by DealOasis |
| Centrepoint | `centrepoint_uae` AED | Selected offers published by DealOasis, linked to the UAE product SKU |
| Noon | `noon_uae` AED | Selected UAE offers published by DealOasis, with seller-specific links |
| Namshi | `namshi_uae` AED | Selected UAE offers published by DealOasis |
| N11 | `n11_tr` TRY | Selected offers rechecked by İndirim Uzmanı |
| Hepsiburada | `hepsiburada_tr` TRY | Selected offers rechecked by İndirim Uzmanı |
| Trendyol | `trendyol_tr` TL; `trendyol_uae` AED | Browser-backed internal search API |
| Shein | `shein_tr` TL; `shein_uae` AED | Browser listing state |
| Modanisa | `modanisa_tr` TL; `modanisa_uae` **USD** | Visible outlet listing prices; shipping country set per session |
| Level Shoes | `levelshoes_uae` AED | Women's, men's and kids' footwear listing state |
| Amazon | `amazon_ae` AED; `amazon_sa` SAR; `amazon_tr` TRY | Goldbox deal cards / embedded discount widget |
| Cider | `cider_global` USD | Public Sale collection cards |
| Decathlon | `decathlon_uae` AED | Public Shopify sale feed with stocked variant prices |
| Nike | `nike_uae` AED | Sale listing and product-page prices and availability |
| Ounass | `ounass_uae` AED | Public sale product cards |
| Banggood | `banggood_global` USD | Browser-rendered FlashDeals cards |
| LC Waikiki | `lcwaikiki_tr` TRY | Outlet listing cards enriched from product-detail prices |
| Virgin Megastore | `virgin_uae` AED | Clearance listing and product-page prices and availability |
| PUMA | `puma_uae` AED | Sale listings and availability for the linked colour |
| Mumzworld | `mumzworld_uae` AED | Clearance, toys and baby gear with in-stock single-item prices |
| ELC Toys | `elctoys_uae` AED | Public Shopify offers with stocked variant prices |
| Clearance.ae | `clearance_uae` AED | Public Shopify clearance feed with stocked variant prices |
| Faces | `faces_uae` AED | Public sale listing with single-offer prices and stock |
| SQUATWOLF | `squatwolf_uae` AED | Stocked sizes with an unambiguous comparison price |
| Under Armour | `underarmour_uae` AED; `underarmour_sa` SAR | Sale grids with product-page checks; first sale page for Saudi Arabia |
| Jashanmal | `jashanmal_uae` AED | Public Shopify outlet feed with stocked variant prices |
| Toy Corner | `toycorner_uae` AED | Public WooCommerce Store API with stocked single-item sale prices |

These plugins are discovered automatically and synced into SQLite on startup;
no manual store registration or schema migration is needed. Restart the bot
after updating the code. A background job fetches an initial page for stores
that have no saved deals. All use the existing `MIN_DISCOUNT_PCT` filter,
category/search queries, subscriptions and channel-post deduplication.

Modanisa quotes UAE orders in USD. The parser validates country and currency
and uses the displayed product price, excluding basket-threshold promotions
and coupon-only savings. Level Shoes currently returns full-price items in
the sampled pages; these are correctly excluded until actual reductions exist.
Coverage is bounded by `MAX_PAGES_PER_CATEGORY`, not the entire site inventory.

New HTTP scrapers stop on unexpected pages or currency changes. They retain
completed pages if a later request fails, and retry HTTP 429/503 once only when
the requested `Retry-After` delay is at most 60 seconds (60 seconds by default).
Retailer blocking, rate limits and later page changes can still interrupt a run.

Ounass and Banggood share the configured product-card parser. Ounass is
server-rendered and uses the HTTP flow; Banggood renders its cards only in a
real browser and uses the shared browser-rendered flow. Both require visible
current and original prices; sale badges, coupon labels and conditional
promotions are not treated as product discounts.

LC Waikiki uses the shared detail-enrichment flow: the outlet listing supplies
product references and the product page supplies the embedded current and
original price record. Only products with a real price reduction and stock are
saved; listing badges or campaign text alone are ignored. Detail requests are
bounded per listing page by the shared flow's detail limit.

Amazon Turkey's public `/n` URL returned an unavailable response during the
2026-10-25 check, but `/gp/goldbox` returned the public deal widget with
current and basis prices. The Amazon adapter supports both the older Amazon.ae
deal-card markup and this embedded widget format.

Koton Turkey reads listed SKU prices and stock for six clothing departments.
It checks both prices on the same variant and follows each department's next
page. Full-price items keep the catalogue readable but produce no deal.
Basket promotions do not count towards the configured minimum discount.

Farfetch, Carrefour, Sharaf DG, Sun & Sand Sports, Brands For Less, Centrepoint, Namshi and Noon in the UAE cross-check listing and detail prices on DealOasis.
Namshi preserves the variant link and Noon preserves the specific seller offer. Stock and prices come from this publisher. Offers
expire at the start of the second day after publication in UAE local time or sooner if the published price expires earlier.

Hepsiburada Turkey and N11 Turkey use the public İndirim Uzmanı editor catalogue.
This source covers selected offers and preserves the exact product and seller in the
purchase link. Prices must have been checked within 24 hours. Ended,
member-only and unconfirmed offers are excluded. Both published reference
prices must support the configured discount floor. A successful catalogue
read can produce zero qualifying deals.

Other requested stores were investigated on 2026-10-25 but are **not enabled**:

- Sivvi, Temu, DHgate, Boyner, 6thStreet,
  Max Fashion and Styli: HTTP/browser probes
  encountered access-denied pages, protocol errors, DNS failures or empty
  client shells from this environment. These results do not imply permanent
  unavailability from every deployment region.
- Morhipo redirects to Boyner, so it is not registered as an independent store.
- AliExpress: a browser listing was accessible, but the inspected SKU/coupon
  prices did not provide a trustworthy original product price. No discounts are
  inferred from tracking URLs or coupon offers.
- Pinduoduo, JD.com and Taobao did not expose a stable public discounted-product
  listing contract in this environment.

## Tests

```bash
pip install pytest
DB_PATH="$(mktemp /tmp/discount-tests.XXXXXX.db)" pytest tests/
```

The DB override keeps the existing language-preference test away from your
normal database. New store tests use isolated temporary databases and sanitized
public-page fixtures in `tests/fixtures/`; they do not contact retailers or Telegram.

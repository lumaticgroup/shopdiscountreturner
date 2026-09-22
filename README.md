# Trendyol discount bot

Telegram bot that scrapes **every discounted product** across Trendyol's
Turkey (TL) and UAE (AED) storefronts, Shein, and custom dynamic stores,
and delivers them directly to users' own Telegram channels according to their custom configuration.

Users select their language, connect their Telegram channel by adding the bot as administrator with posting permissions, and configure their preferred storefronts, categories, and delivery intervals (15, 30, 60, or 120 minutes).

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
│   └── stores/               # Store scrapers (Trendyol, Shein, Generic API/Header)
├── scripts/inspect_page.py   # diagnostic
├── tests/
│   ├── test_formatters.py
│   └── test_shein_api.py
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

# 3. Start the Telegram Bot
python bot.py
```

## In Telegram

### User Commands & Flow

1. **/start**: First-touch entry. If no language has been chosen, prompts with language selector (`🇮🇷 فارسی` / `🇬🇧 English`). Once chosen, enters channel connection onboarding.
2. **Channel Onboarding Gate**: User adds the bot to their channel as an **admin with message posting permissions** and sends the channel username (e.g. `@mychannel`), numeric ID, or forwards a post from the channel.
3. **Delivery Configuration**:
   - **Sites**: Multi-select toggle of covered storefronts (Trendyol Turkey/UAE, Shein, and custom stores).
   - **Categories**: Multi-select toggle of categories of interest (or all categories if none selected).
   - **Interval**: Delivery frequency (every 15, 30, 60, or 120 minutes).
   - **Finalize / Edit**: Saves per-user configuration in SQLite; can be edited at any time.
4. **/language** (or `/lang`): Switch interface language at any time.

### Admin Commands

| Command | What it does |
|---|---|
| `/admin` | Interactive admin panel (Store management, scrapers reload, samples) |
| `/addstore <json>` | Add or update a dynamic store scraper directly in chat |
| `/delstore <code>` | Delete a dynamic store scraper |
| `/sample_store` | Show copy-pasteable JSON configuration templates for API and Header scrapers |
| `/admin_login <pwd>` | Authenticate as admin via chat password |
| `/admin_logout` | Demote session back to customer mode |

## Dynamic Store Configuration

You can add custom stores without writing new Python code:
1. In chat using `/addstore <JSON>` (see `/sample_store` for templates).
2. In `.env` with variables named `STORE_<NAME>`.

## Tests

```bash
pytest tests/
```

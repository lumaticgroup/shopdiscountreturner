"""
Telegram bot for shopdiscountreturner.
Flow:
  1. Language selection (/language or on first touch)
  2. Channel onboarding gate: user connects a Telegram channel, adds this bot as
     an administrator with message-posting rights, and passes verification.
  3. Interactive configuration phase:
     - Covered storefronts / sites selection (multi-select toggle)
     - Categories of interest (multi-select toggle; empty = all categories)
     - Posting interval (15, 30, 60, 120 minutes)
     - Finalize & Edit lifecycle saved per-user in SQLite
  4. Per-user scheduled delivery job (posts qualifying deals to user channels)
  5. Periodic scraper job (keeps product discount database fresh)
  6. In-bot admin panel (dynamic store management, scrapers reload, samples)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hmac
import json
import logging
import time
from typing import Optional

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MessageOriginChannel,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import channel
import config
import db
import formatters
from formatters import escape_md_v2
import locales
from locales import DEFAULT_LANGUAGE, t
from scraper import scrape_storefront
from scraper.stores import (
    STOREFRONTS,
    get_storefront,
    refresh_dynamic_stores,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("bot")

# Scrape serialization lock
_scrape_lock = asyncio.Lock()
# Per-chat delivery in-progress lock set to prevent overlapping concurrent runs
_delivering_chats: set[int] = set()


# ---------- Security & Login Rate-Limiting ----------

_LOGIN_ATTEMPTS: dict[int, list[float]] = {}
_MAX_LOGIN_ATTEMPTS = 5
_LOCKOUT_WINDOW_SECONDS = 300


def _record_failed_login(chat_id: int) -> None:
    now = time.time()
    attempts = [t for t in _LOGIN_ATTEMPTS.get(chat_id, []) if now - t < _LOCKOUT_WINDOW_SECONDS]
    attempts.append(now)
    _LOGIN_ATTEMPTS[chat_id] = attempts


def _check_login_rate_limit(chat_id: int) -> tuple[bool, int]:
    now = time.time()
    attempts = [t for t in _LOGIN_ATTEMPTS.get(chat_id, []) if now - t < _LOCKOUT_WINDOW_SECONDS]
    _LOGIN_ATTEMPTS[chat_id] = attempts
    if len(attempts) >= _MAX_LOGIN_ATTEMPTS:
        cooldown = int(_LOCKOUT_WINDOW_SECONDS - (now - attempts[0]))
        return False, max(0, cooldown)
    return True, 0


def _clear_login_attempts(chat_id: int) -> None:
    _LOGIN_ATTEMPTS.pop(chat_id, None)


# ---------- Language & Role Helpers ----------

def _user_lang(chat_id: int) -> str:
    try:
        return db.get_language_pref(chat_id) or DEFAULT_LANGUAGE
    except Exception:
        return DEFAULT_LANGUAGE


def _is_admin(chat_id: int) -> bool:
    if config.ADMIN_CHAT_IDS and chat_id in config.ADMIN_CHAT_IDS:
        return True
    return db.role_for_chat(chat_id) == "admin"


def _storefront_display(code: str, lang: str = "fa") -> str:
    key = f"sf_{code}"
    if key in locales.STRINGS:
        return t(key, lang)
    try:
        s = get_storefront(code)
        return f"{s.display_name} ({s.currency})"
    except Exception:
        pass
    try:
        ds = db.get_dynamic_store(code)
        if ds:
            return f"{ds['display_name']} ({ds['currency']})"
    except Exception:
        pass
    return code


def _available_storefronts() -> list[tuple[str, str]]:
    """Return sorted list of (storefront_code, display_name)."""
    seen = set()
    result = []
    for code, sf in STOREFRONTS.items():
        if code not in seen:
            seen.add(code)
            result.append((code, sf.display_name))
    try:
        dyn_stores = db.list_dynamic_stores(enabled_only=True)
        for s in dyn_stores:
            sf_code = s.get("storefront_code") or s.get("code")
            if sf_code and sf_code not in seen:
                seen.add(sf_code)
                result.append((sf_code, s.get("display_name", sf_code)))
    except Exception:
        pass
    return result


# ---------- Keyboards & UI Builders ----------

def _language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🇮🇷 فارسی", callback_data="lang:fa"),
            InlineKeyboardButton("🇬🇧 English", callback_data="lang:en"),
        ]
    ])


def _render_username_required(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup]:
    text = t("username_required_prompt", lang)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(t("btn_check_username", lang), callback_data="user:check_username")]
    ])
    return text, kb


def _render_ask_account(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup]:
    text = t("ask_account_prompt", lang)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(t("btn_have_account", lang), callback_data="sub:have")],
        [InlineKeyboardButton(t("btn_new_account", lang), callback_data="sub:new")],
    ])
    return text, kb


def _render_currency_picker(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup]:
    text = t("payment_currency_prompt", lang)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(t("btn_currency_aed", lang), callback_data="sub:curr:AED")],
        [InlineKeyboardButton(t("btn_currency_toman", lang), callback_data="sub:curr:TOMAN")],
    ])
    return text, kb


def _render_payment_pending(
    lang: str, username: str, currency: str
) -> tuple[str, InlineKeyboardMarkup]:
    curr_label = "AED (درهم)" if currency.upper() == "AED" else "Toman (تومان)"
    text = t(
        "payment_pending_notice",
        lang,
        username=escape_md_v2(username or "---"),
        currency=escape_md_v2(curr_label),
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(t("btn_check_username", lang), callback_data="sub:have")],
        [InlineKeyboardButton(t("btn_renew_subscription", lang), callback_data="sub:pay")],
    ])
    return text, kb


def _render_subscription_expired(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup]:
    text = t("sub_expired_notice", lang)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(t("btn_renew_subscription", lang), callback_data="sub:pay")],
    ])
    return text, kb


def _render_onboarding_prompt(
    bot_username: Optional[str], lang: str = "fa", is_admin: bool = False
) -> tuple[str, Optional[InlineKeyboardMarkup]]:
    bot_name = escape_md_v2(bot_username or "bot")
    text = t("onboarding_channel_prompt", lang, bot=bot_name)
    rows = []
    if is_admin:
        rows.append([InlineKeyboardButton(t("btn_switch_admin", lang), callback_data="admin:menu")])
    kb = InlineKeyboardMarkup(rows) if rows else None
    return text, kb


def _render_config_menu(
    cfg: dict, lang: str = "fa", is_admin: bool = False
) -> tuple[str, InlineKeyboardMarkup]:
    channel_display = cfg.get("channel_title") or cfg.get("channel_id") or "---"

    sites = cfg.get("sites") or []
    if sites:
        sites_display = ", ".join(_storefront_display(s, lang) for s in sites)
    else:
        sites_display = t("cfg_none_selected", lang)

    categories = cfg.get("categories") or []
    if categories:
        cat_names = []
        for cid in categories:
            cat = db.get_category(cid)
            if cat:
                cat_names.append(cat["name"])
        categories_display = ", ".join(cat_names) if cat_names else t("cfg_all_categories", lang)
    else:
        categories_display = t("cfg_all_categories", lang)

    interval_minutes = cfg.get("interval_minutes") or 60

    sub_banner = ""
    chat_id = cfg.get("chat_id")
    if chat_id and not is_admin:
        sub = db.get_user_subscription(chat_id)
        if sub.get("is_active") and sub.get("expires_at"):
            sub_banner = t(
                "sub_status_banner",
                lang,
                days=sub["remaining_days"],
                date=escape_md_v2(sub["expires_at"][:10]),
            ) + "\n\n"

    text = sub_banner + t(
        "config_menu_body",
        lang,
        channel=escape_md_v2(channel_display),
        sites=escape_md_v2(sites_display),
        categories=escape_md_v2(categories_display),
        interval=interval_minutes,
    )

    rows = [
        [
            InlineKeyboardButton(t("btn_config_sites", lang), callback_data="cfg:sites"),
            InlineKeyboardButton(t("btn_config_cats", lang), callback_data="cfg:cats"),
        ],
        [
            InlineKeyboardButton(t("btn_config_interval", lang), callback_data="cfg:interval"),
            InlineKeyboardButton(t("btn_config_channel", lang), callback_data="cfg:channel"),
        ],
        [
            InlineKeyboardButton(t("btn_config_finalize", lang), callback_data="cfg:finalize"),
        ],
    ]
    if is_admin:
        rows.append([InlineKeyboardButton(t("btn_switch_admin", lang), callback_data="admin:menu")])

    return text, InlineKeyboardMarkup(rows)


def _render_sites_menu(cfg: dict, lang: str = "fa") -> tuple[str, InlineKeyboardMarkup]:
    available = _available_storefronts()
    selected_sites = set(cfg.get("sites") or [])
    rows = []
    for code, display_name in available:
        checked = "✅" if code in selected_sites else "◻️"
        label = f"{checked} {display_name}"
        rows.append([InlineKeyboardButton(label, callback_data=f"cfg:site:{code}")])

    rows.append([InlineKeyboardButton(t("btn_config_back", lang), callback_data="cfg:menu")])
    text = t("cfg_sites_prompt", lang)
    return text, InlineKeyboardMarkup(rows)


def _render_cats_menu(cfg: dict, lang: str = "fa") -> Optional[tuple[str, InlineKeyboardMarkup]]:
    sites = cfg.get("sites") or []
    if not sites:
        return None

    top_cats: list[dict] = []
    seen_ids = set()
    for sf in sites:
        try:
            for cat in db.list_top_categories(sf):
                if cat["id"] not in seen_ids:
                    seen_ids.add(cat["id"])
                    top_cats.append(cat)
        except Exception:
            pass

    if not top_cats:
        text = t("cfg_cats_empty", lang)
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(t("btn_config_back", lang), callback_data="cfg:menu")],
        ])
        return text, kb

    selected_ids = set(cfg.get("categories") or [])
    rows = []
    current_row = []
    for cat in top_cats:
        cat_id = cat["id"]
        checked = "✅" if cat_id in selected_ids else "◻️"
        label = f"{checked} {cat['name']}"
        current_row.append(InlineKeyboardButton(label, callback_data=f"cfg:cat:{cat_id}"))
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)

    rows.append([InlineKeyboardButton(t("btn_config_back", lang), callback_data="cfg:menu")])
    text = t("cfg_cats_prompt", lang)
    return text, InlineKeyboardMarkup(rows)


def _render_interval_menu(cfg: dict, lang: str = "fa") -> tuple[str, InlineKeyboardMarkup]:
    current_interval = int(cfg.get("interval_minutes") or 60)
    intervals = [
        (15, t("btn_interval_15", lang)),
        (30, t("btn_interval_30", lang)),
        (60, t("btn_interval_60", lang)),
        (120, t("btn_interval_120", lang)),
    ]
    rows = []
    for mins, label in intervals:
        checked = "✅ " if mins == current_interval else ""
        rows.append([InlineKeyboardButton(f"{checked}{label}", callback_data=f"cfg:int:{mins}")])

    rows.append([InlineKeyboardButton(t("btn_config_back", lang), callback_data="cfg:menu")])
    text = t("cfg_interval_prompt", lang)
    return text, InlineKeyboardMarkup(rows)


def _render_finalized_summary(
    cfg: dict, lang: str = "fa", is_admin: bool = False
) -> tuple[str, InlineKeyboardMarkup]:
    channel_display = cfg.get("channel_title") or cfg.get("channel_id") or "---"
    sites = cfg.get("sites") or []
    if sites:
        sites_display = ", ".join(_storefront_display(s, lang) for s in sites)
    else:
        sites_display = t("cfg_none_selected", lang)

    categories = cfg.get("categories") or []
    if categories:
        cat_names = []
        for cid in categories:
            cat = db.get_category(cid)
            if cat:
                cat_names.append(cat["name"])
        categories_display = ", ".join(cat_names) if cat_names else t("cfg_all_categories", lang)
    else:
        categories_display = t("cfg_all_categories", lang)

    interval_minutes = cfg.get("interval_minutes") or 60

    sub_banner = ""
    chat_id = cfg.get("chat_id")
    if chat_id and not is_admin:
        sub = db.get_user_subscription(chat_id)
        if sub.get("is_active") and sub.get("expires_at"):
            sub_banner = t(
                "sub_status_banner",
                lang,
                days=sub["remaining_days"],
                date=escape_md_v2(sub["expires_at"][:10]),
            ) + "\n\n"

    text = sub_banner + t(
        "cfg_finalized_summary",
        lang,
        channel=escape_md_v2(channel_display),
        sites=escape_md_v2(sites_display),
        categories=escape_md_v2(categories_display),
        interval=interval_minutes,
    )

    rows = [
        [InlineKeyboardButton(t("btn_config_edit", lang), callback_data="cfg:edit")],
    ]
    if is_admin:
        rows.append([InlineKeyboardButton(t("btn_switch_admin", lang), callback_data="admin:menu")])

    return text, InlineKeyboardMarkup(rows)


# ---------- Admin In-Bot Menu Builders ----------

def _admin_menu_text_and_markup(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup, ParseMode]:
    stores = db.list_dynamic_stores(enabled_only=False)
    enabled_count = sum(1 for s in stores if s.get("enabled", 1))
    total_count = len(stores)

    text = t(
        "admin_dashboard_title",
        lang,
        enabled=enabled_count,
        total=total_count,
        mode="Per-User",
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(t("btn_admin_stores", lang), callback_data="admin:stores"),
            InlineKeyboardButton(t("btn_admin_add_guide", lang), callback_data="admin:add_guide"),
        ],
        [
            InlineKeyboardButton(t("btn_admin_scrape_all", lang), callback_data="admin:scrape_all"),
            InlineKeyboardButton(t("btn_admin_reload", lang), callback_data="admin:reload"),
        ],
        [
            InlineKeyboardButton(t("btn_admin_templates", lang), callback_data="admin:samples"),
            InlineKeyboardButton(t("btn_admin_customer_view", lang), callback_data="admin:customer_view"),
        ],
    ])
    return text, kb, ParseMode.MARKDOWN_V2


def _build_stores_list_keyboard(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup, ParseMode]:
    stores = db.list_dynamic_stores(enabled_only=False)
    if not stores:
        text = t("dynamic_stores_empty", lang)
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(t("btn_admin_add_guide", lang), callback_data="admin:add_guide")],
            [InlineKeyboardButton(t("btn_admin_back_menu", lang), callback_data="admin:menu")],
        ])
        return text, kb, ParseMode.MARKDOWN_V2

    rows: list[list[InlineKeyboardButton]] = []
    for s in stores:
        status_icon = "🟢" if s.get("enabled", 1) else "🔴"
        label = f"{status_icon} {s['display_name']} ({s['code']})"
        rows.append([InlineKeyboardButton(label, callback_data=f"admin:store:{s['code']}")])

    rows.append([
        InlineKeyboardButton(t("btn_admin_add_guide", lang), callback_data="admin:add_guide"),
        InlineKeyboardButton(t("btn_admin_reload", lang), callback_data="admin:reload"),
    ])
    rows.append([InlineKeyboardButton(t("btn_admin_back_menu", lang), callback_data="admin:menu")])

    text = t("dynamic_stores_list_title", lang)
    return text, InlineKeyboardMarkup(rows), ParseMode.MARKDOWN_V2


def _build_store_detail(code: str, lang: str = "fa") -> tuple[str, InlineKeyboardMarkup, ParseMode]:
    store = db.get_dynamic_store(code)
    if not store:
        return (
            "Store not found\\.",
            InlineKeyboardMarkup([[InlineKeyboardButton(t("btn_admin_back_stores", lang), callback_data="admin:stores")]]),
            ParseMode.MARKDOWN_V2,
        )

    is_enabled = bool(store.get("enabled", 1))
    status_str = "🟢 Enabled" if is_enabled else "🔴 Disabled"
    toggle_label = t("btn_store_disable", lang) if is_enabled else t("btn_store_enable", lang)

    text = (
        f"🏬 *Store:* `{escape_md_v2(store['display_name'])}`\n\n"
        f"• *Code:* `{escape_md_v2(store['code'])}`\n"
        f"• *Flow Type:* `{escape_md_v2(store['flow_type'])}`\n"
        f"• *Storefront Code:* `{escape_md_v2(store['storefront_code'])}`\n"
        f"• *Currency:* `{escape_md_v2(store['currency'])}`\n"
        f"• *Base URL:* {escape_md_v2(store['base_url'])}\n"
        f"• *Status:* {status_str}\n"
        f"• *Updated:* `{escape_md_v2(str(store.get('updated_at', '')))}`\n"
    )

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(toggle_label, callback_data=f"admin:toggle:{code}"),
            InlineKeyboardButton(t("btn_store_delete", lang), callback_data=f"admin:del:{code}"),
        ],
        [InlineKeyboardButton(t("btn_admin_back_stores", lang), callback_data="admin:stores")],
    ])
    return text, kb, ParseMode.MARKDOWN_V2


# ---------- Commands ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    First touch:
      1. If no language chosen, prompt with language selector.
      2. If non-admin: require username & verify active subscription or trial.
      3. If onboarding_step == 'channel' (or no channel_id): prompt user to connect channel.
      4. If onboarding_step == 'config' and not finalized: show config menu.
      5. If finalized: show configuration summary with edit button.
    """
    chat_id = update.effective_chat.id
    lang_pref = db.get_language_pref(chat_id)
    if not lang_pref:
        await update.effective_message.reply_text(
            t("lang_picker_prompt", "fa"),
            reply_markup=_language_keyboard(),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    lang = lang_pref
    cfg = db.ensure_user_config(chat_id)
    is_admin_user = _is_admin(chat_id)
    eff_user = update.effective_user

    # Non-admins must have a username and an active subscription/trial
    if not is_admin_user:
        username = eff_user.username if eff_user else None
        if not username:
            text, kb = _render_username_required(lang)
            await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        db.ensure_user_account(
            chat_id=chat_id,
            username=username,
            first_name=eff_user.first_name if eff_user else None,
        )

        sub = db.get_user_subscription(chat_id)
        if not sub.get("is_active"):
            status = sub.get("status")
            if status in ("pending_payment", "pending_approval"):
                text, kb = _render_payment_pending(lang, username, sub.get("currency") or "AED")
                await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return
            if status == "expired":
                text, kb = _render_subscription_expired(lang)
                await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return
            text, kb = _render_ask_account(lang)
            await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

    if cfg.get("finalized"):
        text, kb = _render_finalized_summary(cfg, lang, is_admin=is_admin_user)
        await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    if cfg.get("onboarding_step") == "config" and cfg.get("channel_id"):
        text, kb = _render_config_menu(cfg, lang, is_admin=is_admin_user)
        await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    # Onboarding step 'channel'
    text, kb = _render_onboarding_prompt(context.bot.username, lang, is_admin=is_admin_user)
    await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)


async def language_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Switch language command."""
    await update.effective_message.reply_text(
        t("lang_picker_prompt", "fa"),
        reply_markup=_language_keyboard(),
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Open in-bot administrator dashboard."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return
    text, kb, mode = _admin_menu_text_and_markup(lang)
    await update.effective_message.reply_text(text, reply_markup=kb, parse_mode=mode)


# ---------- Admin Store & Auth Commands ----------

async def addstore_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only: Add or update dynamic store via JSON payload."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    raw_text = update.effective_message.text or ""
    parts = raw_text.split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        await update.effective_message.reply_text(t("addstore_usage", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    raw_json = parts[1].strip()
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError as e:
        await update.effective_message.reply_text(
            f"❌ *Invalid JSON:*\n`{escape_md_v2(str(e))}`",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    if not isinstance(data, dict):
        await update.effective_message.reply_text("❌ Payload must be a JSON object.")
        return

    required = ("code", "display_name", "flow_type", "base_url", "currency", "storefront_code", "config")
    missing = [k for k in required if k not in data]
    if missing:
        await update.effective_message.reply_text(
            f"❌ Missing required keys: `{', '.join(missing)}`",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    flow_type = data["flow_type"]
    if flow_type not in ("api", "header"):
        await update.effective_message.reply_text(
            "❌ `flow_type` must be either `'api'` or `'header'`.",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    config_obj = data["config"]
    if not isinstance(config_obj, dict) or "list_url" not in config_obj or "fields" not in config_obj:
        await update.effective_message.reply_text(
            "❌ `config` must be an object containing `list_url` and `fields`.",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    code = str(data["code"]).strip()
    db.upsert_dynamic_store(
        code=code,
        display_name=str(data["display_name"]).strip(),
        flow_type=flow_type,
        base_url=str(data["base_url"]).strip(),
        currency=str(data["currency"]).strip(),
        storefront_code=str(data["storefront_code"]).strip(),
        config_json=json.dumps(config_obj),
        enabled=bool(data.get("enabled", True)),
        created_by=None,
    )
    refresh_dynamic_stores()

    await update.effective_message.reply_text(
        t("store_saved_success", lang, code=escape_md_v2(code)),
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def delstore_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only: Delete a dynamic store by code."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    args = context.args or []
    if not args:
        await update.effective_message.reply_text(t("delstore_usage", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    code = args[0].strip()
    if not db.get_dynamic_store(code):
        await update.effective_message.reply_text(
            t("store_not_found", lang, code=escape_md_v2(code)),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    db.delete_dynamic_store(code)
    refresh_dynamic_stores()
    await update.effective_message.reply_text(
        t("store_deleted_success", lang, code=escape_md_v2(code)),
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def sample_store_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only: Show copy-pasteable store configuration templates."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    sample_api = {
        "code": "dummyjson",
        "display_name": "DummyJSON",
        "flow_type": "api",
        "base_url": "https://dummyjson.com",
        "currency": "USD",
        "storefront_code": "dummyjson_com",
        "enabled": True,
        "config": {
            "list_url": "https://dummyjson.com/products",
            "items_path": "products",
            "fields": {
                "id": "id",
                "name": "title",
                "brand": "brand",
                "price": "price",
                "original_price": "price",
                "discount_pct": "discountPercentage",
                "url": "https://dummyjson.com/products/{id}",
                "image_url": "thumbnail",
            },
        },
    }

    text = (
        "📋 *Dynamic Store Template (API Flow)*\n\n"
        "Copy and run with `/addstore <JSON>`:\n\n"
        f"```json\n{json.dumps(sample_api, indent=2)}\n```"
    )
    if hasattr(update, "effective_message") and update.effective_message:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.MARKDOWN_V2)
    elif hasattr(update, "edit_message_text"):
        await update.edit_message_text(text, parse_mode=ParseMode.MARKDOWN_V2)


async def admin_login_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Claim admin status in chat using the configured admin password."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)

    try:
        if update.effective_message:
            await update.effective_message.delete()
    except Exception:
        pass

    allowed, cooldown = _check_login_rate_limit(chat_id)
    if not allowed:
        mins = (cooldown + 59) // 60
        lockout_msg = (
            f"⛔ *Too many failed attempts*\\.\n\n"
            f"Please wait *{mins} {'minutes' if mins > 1 else 'minute'}* before trying `/admin_login` again\\."
            if lang != "fa"
            else
            f"⛔ *تعداد تلاش‌های ناموفق بیش از حد مجاز است*\\.\n\n"
            f"لطفاً *{mins} دقیقه* صبر کنید و مجدداً تلاش نمایید\\."
        )
        await update.effective_chat.send_message(lockout_msg, parse_mode=ParseMode.MARKDOWN_V2)
        return

    args = context.args or []
    if not args:
        await update.effective_chat.send_message(
            t("admin_login_usage", lang), parse_mode=ParseMode.MARKDOWN_V2
        )
        return

    password = args[0].strip()
    admin_pw = (config.ADMIN_PASSWORD or "").strip()
    if not admin_pw or len(admin_pw) < 8:
        disabled_msg = (
            "⚠️ In\\-chat admin password login is disabled\\.\n"
            "Please configure a strong `ADMIN_PASSWORD` (min 8 chars) or use `ADMIN_CHAT_IDS`\\."
        )
        await update.effective_chat.send_message(disabled_msg, parse_mode=ParseMode.MARKDOWN_V2)
        return

    if hmac.compare_digest(password, admin_pw):
        _clear_login_attempts(chat_id)
        admin_user = db.get_user_by_email("admin@bot.local")
        if not admin_user:
            admin_id = db.create_user("admin@bot.local", "in_bot_admin", role="admin")
        else:
            admin_id = admin_user["id"]
        db.link_chat_to_user(chat_id, admin_id)

        text, kb, mode = _admin_menu_text_and_markup(lang)
        user_name = update.effective_user.first_name or ("مدیر" if lang == "fa" else "Admin")
        await update.effective_chat.send_message(
            f"{t('admin_login_success', lang)}\n\n"
            f"*Welcome, Administrator {escape_md_v2(user_name)}*\n\n" + text,
            reply_markup=kb,
            parse_mode=mode,
        )
    else:
        _record_failed_login(chat_id)
        remaining_attempts = max(0, _MAX_LOGIN_ATTEMPTS - len(_LOGIN_ATTEMPTS.get(chat_id, [])))
        warn = (
            f"\n\n_Remaining attempts: {remaining_attempts}_"
            if lang != "fa"
            else f"\n\n_تلاش‌های باقیمانده: {remaining_attempts}_"
        )
        await update.effective_chat.send_message(
            f"{t('admin_login_invalid', lang)}{warn if remaining_attempts > 0 else ''}",
            parse_mode=ParseMode.MARKDOWN_V2 if remaining_attempts > 0 else None,
        )


async def admin_logout_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Demote current chat back to regular customer mode."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    from db.sqlite_backend import _conn
    with _conn() as c:
        c.execute("DELETE FROM chat_links WHERE chat_id = ?", (chat_id,))

    cfg = db.ensure_user_config(chat_id)
    if cfg.get("finalized"):
        text, kb = _render_finalized_summary(cfg, lang, is_admin=False)
    elif cfg.get("onboarding_step") == "config" and cfg.get("channel_id"):
        text, kb = _render_config_menu(cfg, lang, is_admin=False)
    else:
        text, kb = _render_onboarding_prompt(context.bot.username, lang, is_admin=False)

    await update.effective_message.reply_text(
        t("admin_logged_out", lang),
        reply_markup=kb,
        parse_mode=ParseMode.MARKDOWN_V2,
    )


# ---------- Channel Connection & Admin Verification Handler ----------

async def on_text_or_forward(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles channel connection when user is at onboarding_step == 'channel'.
    Accepts forwarded posts from channels, @channel usernames, numeric IDs, or t.me links.
    Verifies that this bot is an administrator with can_post_messages permissions.
    """
    if not update.effective_chat or not update.effective_message:
        return
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    cfg = db.ensure_user_config(chat_id)
    msg = update.effective_message
    is_admin_user = _is_admin(chat_id)

    if not is_admin_user:
        eff_user = update.effective_user
        username = eff_user.username if eff_user else None
        if not username:
            text, kb = _render_username_required(lang)
            await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        db.ensure_user_account(
            chat_id=chat_id,
            username=username,
            first_name=eff_user.first_name if eff_user else None,
        )

        sub = db.get_user_subscription(chat_id)
        if not sub.get("is_active"):
            status = sub.get("status")
            if status in ("pending_payment", "pending_approval"):
                text, kb = _render_payment_pending(lang, username, sub.get("currency") or "AED")
                await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return
            if status == "expired":
                text, kb = _render_subscription_expired(lang)
                await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return
            text, kb = _render_ask_account(lang)
            await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

    if cfg.get("onboarding_step") != "channel":
        return

    msg = update.effective_message
    target: Optional[str | int] = None

    # Check forward_origin (python-telegram-bot >= 21)
    origin = getattr(msg, "forward_origin", None)
    if origin and isinstance(origin, MessageOriginChannel) and origin.chat:
        target = origin.chat.id
    elif getattr(msg, "forward_from_chat", None):
        target = msg.forward_from_chat.id
    elif msg.text:
        text = msg.text.strip()
        if text.startswith("/"):
            return
        if "t.me/" in text:
            part = text.split("t.me/")[-1].split("/")[0].split("?")[0]
            if part and not part.startswith("+"):
                target = f"@{part}" if not part.startswith("@") else part
        elif text.startswith("@"):
            target = text
        elif text.lstrip("-").isdigit():
            target = int(text)

    if not target:
        await msg.reply_text(
            t("onboarding_verify_invalid", lang),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    # 1. Fetch chat info to verify the target exists and is an actual channel
    try:
        chat_obj = await context.bot.get_chat(target)
    except Exception as exc:
        logger.warning("get_chat failed for target %s: %s", target, exc)
        await msg.reply_text(
            t("onboarding_verify_invalid", lang),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    # Check if the target is actually a channel (not a private user, bot, or regular group)
    if getattr(chat_obj, "type", None) != "channel":
        await msg.reply_text(
            t("onboarding_verify_not_a_channel", lang),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    # 2. Verify bot is member and admin of the channel with post permission
    try:
        member = await context.bot.get_chat_member(chat_id=chat_obj.id, user_id=context.bot.id)
    except Exception as exc:
        logger.warning("get_chat_member failed for target %s: %s", target, exc)
        await msg.reply_text(
            t("onboarding_verify_not_admin", lang),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    is_admin_member = member.status in ("creator", "administrator")
    can_post = True
    if member.status == "administrator":
        can_post = bool(getattr(member, "can_post_messages", False))

    if not is_admin_member or not can_post:
        await msg.reply_text(
            t("onboarding_verify_not_admin", lang),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    channel_title = chat_obj.title or (f"@{chat_obj.username}" if chat_obj.username else str(chat_obj.id))
    canonical_channel_id = str(chat_obj.id)
    db.set_user_config_channel(chat_id, canonical_channel_id, channel_title)

    await msg.reply_text(
        t("onboarding_verify_ok", lang, channel=escape_md_v2(channel_title)),
        parse_mode=ParseMode.MARKDOWN_V2,
    )

    updated_cfg = db.get_user_config(chat_id) or cfg
    menu_text, menu_kb = _render_config_menu(updated_cfg, lang, is_admin=_is_admin(chat_id))
    await msg.reply_text(
        menu_text,
        reply_markup=menu_kb,
        parse_mode=ParseMode.MARKDOWN_V2,
    )


# ---------- Callback Query Router ----------

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.data:
        return
    data = query.data
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)

    # 1. Language selection
    if data.startswith("lang:"):
        chosen_lang = data.split(":")[1]
        db.set_language_pref(chat_id, chosen_lang)
        lang = chosen_lang
        await query.answer()

        is_admin_user = _is_admin(chat_id)
        eff_user = query.from_user

        if not is_admin_user:
            username = eff_user.username if eff_user else None
            if not username:
                text, kb = _render_username_required(lang)
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return

            db.ensure_user_account(
                chat_id=chat_id,
                username=username,
                first_name=eff_user.first_name if eff_user else None,
            )

            sub = db.get_user_subscription(chat_id)
            if not sub.get("is_active"):
                status = sub.get("status")
                if status in ("pending_payment", "pending_approval"):
                    text, kb = _render_payment_pending(lang, username, sub.get("currency") or "AED")
                    await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                    return
                if status == "expired":
                    text, kb = _render_subscription_expired(lang)
                    await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                    return
                text, kb = _render_ask_account(lang)
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return

        cfg = db.ensure_user_config(chat_id)
        if cfg.get("onboarding_step") == "channel" or not cfg.get("channel_id"):
            text, kb = _render_onboarding_prompt(context.bot.username, lang, is_admin_user)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        elif cfg.get("finalized"):
            text, kb = _render_finalized_summary(cfg, lang, is_admin_user)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        else:
            text, kb = _render_config_menu(cfg, lang, is_admin_user)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    # 2. Username check
    if data == "user:check_username":
        eff_user = query.from_user
        username = eff_user.username if eff_user else None
        if not username:
            await query.answer(t("username_required_prompt", lang)[:50], show_alert=True)
            text, kb = _render_username_required(lang)
            try:
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            except Exception:
                pass
            return

        db.ensure_user_account(
            chat_id=chat_id,
            username=username,
            first_name=eff_user.first_name if eff_user else None,
        )
        await query.answer("✅")

        sub = db.get_user_subscription(chat_id)
        if not sub.get("is_active"):
            status = sub.get("status")
            if status in ("pending_payment", "pending_approval"):
                text, kb = _render_payment_pending(lang, username, sub.get("currency") or "AED")
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return
            if status == "expired":
                text, kb = _render_subscription_expired(lang)
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                return
            text, kb = _render_ask_account(lang)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        cfg = db.ensure_user_config(chat_id)
        if cfg.get("onboarding_step") == "channel" or not cfg.get("channel_id"):
            text, kb = _render_onboarding_prompt(context.bot.username, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        elif cfg.get("finalized"):
            text, kb = _render_finalized_summary(cfg, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        else:
            text, kb = _render_config_menu(cfg, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    # 3. Subscription status and trial choices
    if data == "sub:have":
        eff_user = query.from_user
        username = eff_user.username if eff_user else None
        if username:
            db.ensure_user_account(chat_id, username=username, first_name=eff_user.first_name)
        sub = db.get_user_subscription(chat_id)
        if sub.get("is_active"):
            await query.answer("✅")
            cfg = db.ensure_user_config(chat_id)
            if cfg.get("onboarding_step") == "channel" or not cfg.get("channel_id"):
                text, kb = _render_onboarding_prompt(context.bot.username, lang, _is_admin(chat_id))
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            elif cfg.get("finalized"):
                text, kb = _render_finalized_summary(cfg, lang, _is_admin(chat_id))
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            else:
                text, kb = _render_config_menu(cfg, lang, _is_admin(chat_id))
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if sub.get("status") in ("pending_payment", "pending_approval"):
            await query.answer()
            text, kb = _render_payment_pending(lang, username or "---", sub.get("currency") or "AED")
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        await query.answer()
        text, kb = _render_currency_picker(lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    if data == "sub:new":
        eff_user = query.from_user
        username = eff_user.username if eff_user else None
        if not username:
            text, kb = _render_username_required(lang)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        db.ensure_user_account(chat_id, username=username, first_name=eff_user.first_name)
        ok, _ = db.grant_free_trial(chat_id, username=username, trial_days=3)
        if ok:
            await query.answer("🎉 3-day trial activated!", show_alert=True)
            sub = db.get_user_subscription(chat_id)
            exp_date = (sub.get("expires_at") or "")[:10]
            trial_text = t("trial_granted", lang, date=escape_md_v2(exp_date))
            channel_text, kb = _render_onboarding_prompt(context.bot.username, lang, _is_admin(chat_id))
            full_text = f"{trial_text}\n\n{channel_text}"
            await query.edit_message_text(full_text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return
        else:
            await query.answer(t("trial_already_used", lang), show_alert=True)
            notice = t("trial_already_used", lang)
            curr_text, kb = _render_currency_picker(lang)
            full_text = f"{notice}\n\n{curr_text}"
            await query.edit_message_text(full_text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

    if data == "sub:pay":
        await query.answer()
        text, kb = _render_currency_picker(lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    if data.startswith("sub:curr:"):
        currency = data.split(":")[2].upper()
        eff_user = query.from_user
        username = eff_user.username or "---"
        db.request_subscription_payment(chat_id, currency=currency)
        await query.answer()

        text, kb = _render_payment_pending(lang, username=username, currency=currency)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)

        curr_label = "AED (50 درهم)" if currency == "AED" else "Toman (3,000,000 تومان)"
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        admin_text = t(
            "admin_payment_alert",
            "fa",
            username=escape_md_v2(username),
            chat_id=chat_id,
            currency=escape_md_v2(curr_label),
            date=escape_md_v2(now_str),
        )
        adm_kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(t("btn_adm_approve_30", "fa"), callback_data=f"adm:sub:approve:{chat_id}"),
                InlineKeyboardButton(t("btn_adm_reject", "fa"), callback_data=f"adm:sub:reject:{chat_id}"),
            ]
        ])
        for adm_id in (config.ADMIN_CHAT_IDS or []):
            try:
                await context.bot.send_message(
                    chat_id=adm_id,
                    text=admin_text,
                    reply_markup=adm_kb,
                    parse_mode=ParseMode.MARKDOWN_V2,
                )
            except Exception:
                logger.exception("Failed notifying admin %s about payment request", adm_id)
        return

    # 4. Admin subscription approvals/rejections from bot alerts
    if data.startswith("adm:sub:approve:"):
        if not _is_admin(chat_id):
            await query.answer(t("admin_only_error", lang), show_alert=True)
            return
        target_chat_id = int(data.split(":")[3])
        target_user = db.get_user_account(target_chat_id)
        target_username = target_user.get("username") if target_user else str(target_chat_id)
        sub = db.grant_subscription_days(target_chat_id, days=30)
        exp_date = (sub.get("expires_at") or "")[:10]

        await query.answer("Approved!")
        done_msg = t("admin_approved_done", lang, username=target_username)
        await query.edit_message_text(f"{done_msg}\n\nExpiry: {exp_date}")

        user_lang = _user_lang(target_chat_id)
        user_notify_text = t(
            "payment_approved_notice",
            user_lang,
            days=30,
            date=escape_md_v2(exp_date),
        )
        try:
            target_cfg = db.get_user_config(target_chat_id) or {}
            if target_cfg.get("onboarding_step") == "channel" or not target_cfg.get("channel_id"):
                prompt_text, kb = _render_onboarding_prompt(context.bot.username, user_lang, False)
                combined = f"{user_notify_text}\n\n{prompt_text}"
                await context.bot.send_message(target_chat_id, combined, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            elif target_cfg.get("finalized"):
                summary_text, kb = _render_finalized_summary(target_cfg, user_lang, False)
                combined = f"{user_notify_text}\n\n{summary_text}"
                await context.bot.send_message(target_chat_id, combined, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            else:
                cfg_text, kb = _render_config_menu(target_cfg, user_lang, False)
                combined = f"{user_notify_text}\n\n{cfg_text}"
                await context.bot.send_message(target_chat_id, combined, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        except Exception:
            logger.exception("Failed notifying user %s about subscription approval", target_chat_id)
        return

    if data.startswith("adm:sub:reject:"):
        if not _is_admin(chat_id):
            await query.answer(t("admin_only_error", lang), show_alert=True)
            return
        target_chat_id = int(data.split(":")[3])
        target_user = db.get_user_account(target_chat_id)
        target_username = target_user.get("username") if target_user else str(target_chat_id)
        db.revoke_subscription(target_chat_id)

        await query.answer("Rejected!")
        done_msg = t("admin_rejected_done", lang, username=target_username)
        await query.edit_message_text(done_msg)

        user_lang = _user_lang(target_chat_id)
        user_reject_text = t("payment_rejected_notice", user_lang)
        re_text, re_kb = _render_currency_picker(user_lang)
        combined = f"{user_reject_text}\n\n{re_text}"
        try:
            await context.bot.send_message(target_chat_id, combined, reply_markup=re_kb, parse_mode=ParseMode.MARKDOWN_V2)
        except Exception:
            logger.exception("Failed notifying user %s about subscription rejection", target_chat_id)
        return

    # 5. Configuration flow & Gate
    if data.startswith("cfg:"):
        cfg = db.ensure_user_config(chat_id)
        is_admin_user = _is_admin(chat_id)

        # Gate check 1: Subscription active
        if not is_admin_user:
            sub = db.get_user_subscription(chat_id)
            if not sub.get("is_active"):
                await query.answer(t("sub_expired_notice", lang)[:50], show_alert=True)
                text, kb = _render_subscription_expired(lang)
                try:
                    await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
                except Exception:
                    pass
                return

        # Gate check 2: configuration is locked until channel is verified
        if cfg.get("onboarding_step") == "channel" or not cfg.get("channel_id"):
            await query.answer(t("onboarding_gate_alert", lang), show_alert=True)
            text, kb = _render_onboarding_prompt(context.bot.username, lang, is_admin_user)
            try:
                await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            except Exception:
                pass
            return

        action = data[len("cfg:"):]

        if action == "menu":
            await query.answer()
            text, kb = _render_config_menu(cfg, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action == "sites":
            await query.answer()
            text, kb = _render_sites_menu(cfg, lang)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action.startswith("site:"):
            code = action[len("site:"):]
            sites = list(cfg.get("sites") or [])
            if code in sites:
                sites.remove(code)
            else:
                sites.append(code)
            db.set_user_config_sites(chat_id, sites)
            cfg = db.get_user_config(chat_id) or cfg
            await query.answer()
            _, kb = _render_sites_menu(cfg, lang)
            await query.edit_message_reply_markup(reply_markup=kb)
            return

        if action == "cats":
            result = _render_cats_menu(cfg, lang)
            if result is None:
                await query.answer(t("cfg_cats_need_sites", lang), show_alert=True)
                return
            await query.answer()
            text, kb = result
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action.startswith("cat:"):
            cat_id = int(action[len("cat:"):])
            cats = list(cfg.get("categories") or [])
            if cat_id in cats:
                cats.remove(cat_id)
            else:
                cats.append(cat_id)
            db.set_user_config_categories(chat_id, cats)
            cfg = db.get_user_config(chat_id) or cfg
            await query.answer()
            result = _render_cats_menu(cfg, lang)
            if result:
                _, kb = result
                await query.edit_message_reply_markup(reply_markup=kb)
            return

        if action == "interval":
            await query.answer()
            text, kb = _render_interval_menu(cfg, lang)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action.startswith("int:"):
            minutes = int(action[len("int:"):])
            db.set_user_config_interval(chat_id, minutes)
            cfg = db.get_user_config(chat_id) or cfg
            await query.answer()
            text, kb = _render_config_menu(cfg, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action == "channel":
            db.set_user_onboarding_step(chat_id, "channel")
            await query.answer()
            text, kb = _render_onboarding_prompt(context.bot.username, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action == "finalize":
            if not cfg.get("sites"):
                await query.answer(t("cfg_finalize_need_site", lang), show_alert=True)
                return
            db.set_user_config_finalized(chat_id, True)
            cfg = db.get_user_config(chat_id) or cfg
            await query.answer()
            text, kb = _render_finalized_summary(cfg, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

        if action == "edit":
            db.set_user_config_finalized(chat_id, False)
            cfg = db.get_user_config(chat_id) or cfg
            await query.answer()
            text, kb = _render_config_menu(cfg, lang, _is_admin(chat_id))
            await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
            return

    # 3. Admin actions
    if data.startswith("admin:"):
        action = data[len("admin:"):]
        await _handle_admin_action(context, query, chat_id, action)
        return


async def _handle_admin_action(
    context: ContextTypes.DEFAULT_TYPE, query, chat_id: int, action: str,
) -> None:
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await query.answer(t("admin_only_error", lang), show_alert=True)
        return

    if action == "menu":
        text, kb, mode = _admin_menu_text_and_markup(lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=mode)
        return

    if action == "stores":
        text, kb, mode = _build_stores_list_keyboard(lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=mode)
        return

    if action == "scrape_all":
        await query.answer(t("scrape_all_starting", lang), show_alert=True)

        async def _run_scrape_all():
            async with _scrape_lock:
                for sf_code in list(STOREFRONTS.keys()):
                    try:
                        await scrape_storefront(
                            sf_code,
                            max_pages_per_category=config.MAX_PAGES_PER_CATEGORY,
                            concurrency=config.SCRAPER_CONCURRENCY,
                        )
                    except Exception:
                        logger.exception("Admin scrape all failed for %s", sf_code)
            await context.bot.send_message(chat_id, t("scrape_all_done", lang))

        asyncio.create_task(_run_scrape_all())
        return

    if action.startswith("store:"):
        code = action[len("store:"):]
        text, kb, mode = _build_store_detail(code, lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=mode)
        return

    if action.startswith("toggle:"):
        code = action[len("toggle:"):]
        store = db.get_dynamic_store(code)
        if store:
            new_state = not bool(store.get("enabled", 1))
            db.set_dynamic_store_enabled(code, new_state)
            refresh_dynamic_stores()
            text, kb, mode = _build_store_detail(code, lang)
            await query.edit_message_text(text, reply_markup=kb, parse_mode=mode)
        return

    if action.startswith("del:"):
        code = action[len("del:"):]
        db.delete_dynamic_store(code)
        refresh_dynamic_stores()
        await query.answer(f"Store '{code}' deleted.", show_alert=True)
        text, kb, mode = _build_stores_list_keyboard(lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=mode)
        return

    if action == "reload":
        refresh_dynamic_stores()
        await query.answer(t("registry_reloaded", lang), show_alert=True)
        return

    if action == "add_guide":
        guide_text = (
            "➕ *Add Dynamic Store Guide*\n\n"
            "To add a new dynamic store scraper, use the command:\n"
            "`/addstore <JSON>`\n\n"
            "Use `/sample_store` to view JSON templates\\.\n"
            "You can also declare stores in your `.env` file with `STORE_<NAME>`\\."
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(t("btn_admin_templates", lang), callback_data="admin:samples")],
            [InlineKeyboardButton(t("btn_admin_back_menu", lang), callback_data="admin:menu")],
        ])
        await query.edit_message_text(guide_text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    if action == "samples":
        await sample_store_cmd(query, context)
        return

    if action == "customer_view":
        cfg = db.ensure_user_config(chat_id)
        if cfg.get("finalized"):
            text, kb = _render_finalized_summary(cfg, lang, is_admin=True)
        elif cfg.get("onboarding_step") == "config" and cfg.get("channel_id"):
            text, kb = _render_config_menu(cfg, lang, is_admin=True)
        else:
            text, kb = _render_onboarding_prompt(context.bot.username, lang, is_admin=True)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN_V2)
        return

    if action == "back_main":
        text, kb, mode = _admin_menu_text_and_markup(lang)
        await query.edit_message_text(text, reply_markup=kb, parse_mode=mode)
        return


# ---------- Scheduled Background Jobs ----------

async def deliver_user_channels_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Every 60 seconds, check all finalized user configs.
    Deliver deals if current time >= last_delivered_at + interval_minutes.
    """
    try:
        configs = db.list_finalized_configs()
    except Exception:
        logger.exception("Failed to query finalized configs for delivery")
        return

    if not configs:
        return

    now = datetime.now(timezone.utc)
    for cfg in configs:
        chat_id = cfg["chat_id"]
        channel_id = cfg.get("channel_id")
        if not channel_id:
            continue

        if chat_id in _delivering_chats:
            logger.debug("Skipping chat %s: delivery already in progress", chat_id)
            continue

        if not _is_admin(chat_id) and not db.is_subscription_active(chat_id):
            logger.debug("Skipping deal delivery for chat %s: subscription not active", chat_id)
            continue

        interval_min = int(cfg.get("interval_minutes") or 60)
        last_str = cfg.get("last_delivered_at")
        if last_str:
            try:
                last_dt = datetime.fromisoformat(last_str)
                if (now - last_dt).total_seconds() < interval_min * 60:
                    continue
            except Exception:
                pass

        lang = _user_lang(chat_id)
        sites = cfg.get("sites") or []
        categories = cfg.get("categories") or []

        _delivering_chats.add(chat_id)
        try:
            candidates = db.list_user_channel_candidates(
                chat_id=chat_id,
                sites=sites,
                category_ids=categories,
                min_discount_pct=config.CHANNEL_MIN_DISCOUNT_PCT,
                limit=15,
            )
            if candidates:
                posted = await channel.post_user_channel_deals(
                    context.bot,
                    chat_id=chat_id,
                    channel_id=channel_id,
                    candidates=candidates,
                    lang=lang,
                )
                logger.info("Delivered %d deals to chat %s (channel %s)", posted, chat_id, channel_id)
        except Exception:
            logger.exception("Delivery error for chat %s (channel %s)", chat_id, channel_id)
        finally:
            _delivering_chats.discard(chat_id)
            try:
                db.set_user_last_delivered(chat_id, now.isoformat())
            except Exception:
                logger.exception("Failed updating last_delivered_at for chat %s", chat_id)


async def periodic_scrape_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep product database fresh by periodically scraping all configured storefronts."""
    async with _scrape_lock:
        for sf_code in list(STOREFRONTS.keys()):
            try:
                await scrape_storefront(
                    sf_code,
                    max_pages_per_category=config.MAX_PAGES_PER_CATEGORY,
                    concurrency=config.SCRAPER_CONCURRENCY,
                )
            except Exception:
                logger.exception("Periodic background scrape failed for %s", sf_code)


# ---------- Application Setup & Main ----------

def _build_application() -> Application:
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    # Commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("language", language_cmd))
    app.add_handler(CommandHandler("lang", language_cmd))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("admin_login", admin_login_cmd))
    app.add_handler(CommandHandler("admin_logout", admin_logout_cmd))
    app.add_handler(CommandHandler("addstore", addstore_cmd))
    app.add_handler(CommandHandler("delstore", delstore_cmd))
    app.add_handler(CommandHandler("sample_store", sample_store_cmd))

    # Channel verification on text / forwarded posts
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text_or_forward))

    # Inline callbacks
    app.add_handler(CallbackQueryHandler(on_callback))

    # Scheduled jobs
    app.job_queue.run_repeating(
        deliver_user_channels_job,
        interval=60,
        first=10,
        name="deliver_user_channels",
    )
    app.job_queue.run_repeating(
        periodic_scrape_job,
        interval=config.AUTO_PUBLISH_INTERVAL_MINUTES * 60,
        first=config.AUTO_PUBLISH_INTERVAL_MINUTES * 60,
        name="periodic_scrape",
    )
    return app


def _load_env_stores_into_db() -> int:
    import env_stores

    specs = env_stores.load_env_stores()
    for spec in specs:
        db.upsert_dynamic_store(
            code=spec["code"],
            display_name=spec["display_name"],
            flow_type=spec["flow_type"],
            base_url=spec["base_url"],
            currency=spec["currency"],
            storefront_code=spec["storefront_code"],
            config_json=spec["config_json"],
            enabled=True,
            created_by=None,
        )
    if specs:
        logger.info("Loaded %s from env", env_stores.summarise(specs))
    return len(specs)


def _start_admin_server() -> None:
    """Run FastAPI admin panel in a background daemon thread."""
    try:
        import os
        import uvicorn
        port = int(os.environ.get("ADMIN_PORT", "8001"))
        host = os.environ.get("ADMIN_HOST", "0.0.0.0")
        logger.info("Starting Web Admin Panel on %s:%s ...", host, port)
        uvicorn.run("web_admin:app", host=host, port=port, log_level="warning")
    except Exception as e:
        logger.exception("Failed to start Web Admin Panel: %s", e)


def main():
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env (see .env.example).")

    db.init_db()
    _load_env_stores_into_db()
    refresh_dynamic_stores()

    import threading
    admin_thread = threading.Thread(target=_start_admin_server, daemon=True, name="web_admin")
    admin_thread.start()

    logger.info("Initializing Pure Telegram Bot (Polling mode)...")
    app = _build_application()
    app.run_polling()


if __name__ == "__main__":
    main()

"""
Telegram bot. Owns:
  - command handlers (/start /storefront /categories /top /outlet /search
    /subscribe /unsubscribe /discounts /publish /admin /addstore /delstore /sample_store /admin_login)
  - inline welcome menu shown to users (mirrors the commands as buttons)
  - in-bot admin panel (dynamic store CRUD, scraper reload, channel publishing)
  - inline-button callbacks (menu, category tree, pagination, storefront,
    publishing mode, admin store management)
  - daily digest job (09:00 UTC by default)
  - auto-publish job: every AUTO_PUBLISH_INTERVAL_MINUTES it refreshes
    every storefront and drains the channel queue, but only when the admin
    has set publish_mode='auto'
  - bounded HTTP workers and a separate browser queue for catalogue refreshes
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import datetime, time as dt_time, timezone
from typing import Iterable
from urllib.parse import urlsplit

from jsonpath_ng.exceptions import JSONPathError
from httpx import HTTPStatusError
from telegram import (
    InaccessibleMessage,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatType, ParseMode
from telegram.error import BadRequest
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
from formatters import (
    escape_md_v2,
    format_product_list,
)
import locales
from locales import t, DEFAULT_LANGUAGE
from scraper import scrape_storefront
from scraper.stores._http import retry_delay
from scraper.stores._browser import EdgeBlocked
from scraper.stores._generic.api import GenericAPIStore
from scraper.stores._generic.header import GenericHeaderStore
from scraper.stores import (
    LEGACY_STOREFRONT_CODES,
    STOREFRONTS,
    _STATIC_CODES,
    _STATIC_STOREFRONTS,
    get_storefront,
    refresh_dynamic_stores,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("bot")

# Only one Chromium session at a time. HTTP stores do not queue behind it.
_refresh_loop = None
_scrape_lock = None
_http_slots = None
_source_locks: dict[str, asyncio.Lock] = {}
_browser_stores = {"banggood", "shein", "trendyol", "lcwaikiki", "hepsiburada", "n11"}
_deal_oasis = {"brandsforless", "carrefour", "centrepoint", "farfetch", "namshi", "noon", "sharafdg", "sssports"}
_last_scrape_at: dict[str, float] = {}

_scrape_all_running = False
_SEARCH_TIMEOUT = 300
_DELETE_TIMEOUT = 300

# Channel posting lock: avoids concurrent drains.
_channel_lock = asyncio.Lock()


def _spawn_channel_firehose(bot) -> None:
    """Drain the channel queue in the background only when auto-publishing is enabled."""
    if _publish_mode() != "auto":
        return
    async def _run():
        async with _channel_lock:
            if _publish_mode() != "auto":
                return
            try:
                await channel.post_qualifying_deals(bot)
            except Exception:
                logger.exception("Channel firehose failed")
    asyncio.get_running_loop().create_task(_run())



# ---------- storefront, language + role helpers ----------

def _user_storefront(chat_id: int) -> str:
    default = config.DEFAULT_STOREFRONT if config.DEFAULT_STOREFRONT in STOREFRONTS else next(iter(STOREFRONTS))
    pref = db.get_storefront_pref(chat_id)
    # Prefs can outlive disabled or deleted storefronts.
    return pref if pref in STOREFRONTS else default


def _user_lang(chat_id: int) -> str:
    try:
        return db.get_language_pref(chat_id) or DEFAULT_LANGUAGE
    except Exception:
        return DEFAULT_LANGUAGE


def _storefront_display(code: str, lang: str = "fa") -> str:
    key = f"sf_{code}"
    if key in locales.STRINGS:
        return t(key, lang)
    try:
        s = get_storefront(code)
        return f"{s.display_name} ({s.currency})"
    except Exception:
        return code


def _is_admin(chat_id: int) -> bool:
    if config.ADMIN_CHAT_IDS and chat_id in config.ADMIN_CHAT_IDS:
        return True
    return db.role_for_chat(chat_id) == "admin"


_PUBLISH_MODES = ("manual", "auto")


def _publish_mode() -> str:
    m = db.get_setting("publish_mode", "manual")
    return m if m in _PUBLISH_MODES else "manual"


def _set_publish_mode(mode: str) -> None:
    if mode not in _PUBLISH_MODES:
        raise ValueError(f"invalid publish mode: {mode!r}")
    db.set_setting("publish_mode", mode)


# ---------- keyboards & menus ----------

def _button(key: str, action: str, lang: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(t(key, lang), callback_data=action)


def _home_row(lang: str) -> list[InlineKeyboardButton]:
    return [_button("btn_home", "menu:home", lang)]


def _route_data(prefix: str, value: str) -> str:
    data = f"{prefix}:{value}"
    if len(data.encode()) <= 64:
        return data
    # Older stores may have codes longer than Telegram's callback data limit.
    digest = hashlib.sha256(value.encode()).hexdigest()[:32]
    return f"{prefix}:~{digest}"


def _route_value(prefix: str, value: str, candidates: Iterable[str]) -> str:
    if value.startswith("~"):
        data = f"{prefix}:{value}"
        return next((code for code in candidates if _route_data(prefix, code) == data), value)
    return value


def _text(key: str, lang: str, **kwargs) -> str:
    """Render a plain-text translation as MarkdownV2."""
    return escape_md_v2(t(key, lang, **kwargs))


def _language_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    rows = [[_button("btn_lang_fa", "lang:fa", "fa"), _button("btn_lang_en", "lang:en", "en")]]
    if lang:
        rows.append(_home_row(lang))
    return InlineKeyboardMarkup(rows)


def _customer_keyboard(
    is_admin: bool = False, lang: str = "fa", *, admin_preview: bool = False,
) -> InlineKeyboardMarkup:
    rows = [
        [_button("btn_top_deals", "menu:top", lang), _button("btn_search", "menu:search", lang)],
        [_button("btn_categories", "menu:categories", lang), _button("btn_outlet", "menu:outlet", lang)],
        [_button("btn_storefront", "menu:storefront", lang), _button("btn_settings", "menu:settings", lang)],
    ]
    if is_admin:
        key = "btn_back_admin" if admin_preview else "btn_switch_admin"
        rows.append([_button(key, "admin:menu", lang)])
    return InlineKeyboardMarkup(rows)


def _home_content(chat_id: int, first_name: str | None, notice: str = ""):
    lang = _user_lang(chat_id)
    name = first_name or ("خریدار" if lang == "fa" else "Shopper")
    storefront = _storefront_display(_user_storefront(chat_id), lang)
    lines = [
        t("welcome_header", lang, name=escape_md_v2(name)),
        t("storefront_label", lang, storefront=escape_md_v2(storefront)),
    ]
    if notice:
        lines.insert(0, notice + "\n")
    return "\n".join(lines), _customer_keyboard(_is_admin(chat_id), lang), ParseMode.MARKDOWN_V2


async def _edit(query, text, markup=None, mode=ParseMode.MARKDOWN_V2):
    try:
        await query.edit_message_text(
            text, reply_markup=markup, parse_mode=mode, disable_web_page_preview=True,
        )
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


# ---------- admin in-bot menu builders ----------

def _admin_menu_text_and_markup(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup, ParseMode]:
    stores = db.list_dynamic_stores(enabled_only=False)
    enabled_count = sum(1 for s in stores if s.get("enabled", 1))
    total_count = len(stores)
    mode = _publish_mode()

    text = t(
        "admin_dashboard_title",
        lang,
        enabled=enabled_count,
        total=total_count,
        mode=t(f"admin_mode_{mode}", lang),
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
            InlineKeyboardButton(t("btn_admin_publishing", lang), callback_data="menu:publish"),
            InlineKeyboardButton(t("btn_admin_templates", lang), callback_data="admin:samples"),
        ],
        [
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
        status = t("admin_store_enabled" if s.get("enabled", 1) else "admin_store_disabled", lang)
        label = f"{s['display_name']} · {status}"
        rows.append([InlineKeyboardButton(label, callback_data=_route_data("admin:store", s["code"]))])

    rows.append([
        InlineKeyboardButton(t("btn_admin_add_guide", lang), callback_data="admin:add_guide"),
        InlineKeyboardButton(t("btn_admin_reload", lang), callback_data="admin:reload"),
    ])
    rows.append([InlineKeyboardButton(t("btn_admin_back_menu", lang), callback_data="admin:menu")])

    text = t("dynamic_stores_list_title", lang)
    return text, InlineKeyboardMarkup(rows), ParseMode.MARKDOWN_V2



def _build_store_detail(code: str, lang: str = "fa"):
    store = db.get_dynamic_store(code)
    back = [_button("btn_admin_back_stores", "admin:stores", lang)]
    if not store:
        return (
            t("store_not_found", lang, code=escape_md_v2(code)),
            InlineKeyboardMarkup([back]), ParseMode.MARKDOWN_V2,
        )

    enabled = bool(store["enabled"])
    status = t("admin_store_enabled" if enabled else "admin_store_disabled", lang)
    summary = _text(
        "admin_store_summary", lang, status=status, code=code, flow=store["flow_type"],
        storefront=store["storefront_code"], currency=store["currency"], url=store["base_url"],
    )
    title = f"*{escape_md_v2(store['display_name'])}*"
    label = "btn_store_disable" if enabled else "btn_store_enable"
    state = "off" if enabled else "on"
    kb = InlineKeyboardMarkup([
        [_button(label, _route_data(f"admin:{state}", code), lang)],
        [_button("btn_store_delete", _route_data("admin:del", code), lang)],
        back,
    ])
    return f"{title}\n\n{summary}", kb, ParseMode.MARKDOWN_V2


# ---------- commands ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    context.user_data.pop(("search", chat_id), None)
    if not db.get_language_pref(chat_id):
        await update.effective_message.reply_text(
            t("lang_picker_prompt", "fa"),
            reply_markup=_language_keyboard(),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return

    text, markup, mode = _home_content(chat_id, update.effective_user.first_name)
    await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=mode)


async def language_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = db.get_language_pref(update.effective_chat.id)
    await update.effective_message.reply_text(
        t("lang_picker_prompt", "fa"),
        reply_markup=_language_keyboard(lang),
        parse_mode=ParseMode.MARKDOWN_V2,
    )


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Open the in-bot admin control panel. Admins only."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(
            t("admin_only_error", lang),
            parse_mode=ParseMode.MARKDOWN_V2,
        )
        return
    text, kb, mode = _admin_menu_text_and_markup(lang)
    await update.effective_message.reply_text(
        text, reply_markup=kb, parse_mode=mode,
    )


# ---------- content helpers (shared by commands and menu callbacks) ----------

def _deal_markup(lang: str, *, retry: bool = False, alternatives: bool = False):
    refresh = "btn_retry" if retry else "btn_refresh_deals"
    rows = [[_button(refresh, "menu:discounts", lang), _button("btn_storefront", "menu:storefront", lang)]]
    if alternatives:
        rows.insert(0, [_button("btn_top_deals", "menu:top", lang)])
    rows.append([_button("btn_categories", "menu:categories", lang)])
    return InlineKeyboardMarkup([*rows, _home_row(lang)])


def _category_user(update: Update, chat_id: int) -> int:
    return getattr(getattr(update, "effective_user", None), "id", chat_id)


def _category_scope(category: dict | None, lang: str) -> str:
    return _text("category_scope", lang, category=category["breadcrumb"]) if category else ""


def _build_top(chat_id: int, outlet_only: bool = False, *, user_id: int | None = None):
    sf, lang = _user_storefront(chat_id), _user_lang(chat_id)
    category = db.get_category_pref(user_id or chat_id, sf)
    products = db.top_discounts(sf, limit=config.DIGEST_TOP_N, outlet_only=outlet_only,
                               category_id=category["id"] if category else None)
    heading = "outlet_deals_header" if outlet_only else "top_deals_header"
    title = t(heading, lang, storefront=_storefront_display(sf, lang))
    empty = f"*{escape_md_v2(title)}*\n\n{t('no_deals_found', lang)}"
    markup = _deal_markup(lang, alternatives=outlet_only)
    body = _with_saved_notice(sf, lang, products, format_product_list(products, title, empty, lang))
    return "\n\n".join(filter(None, (_category_scope(category, lang), body))), markup, ParseMode.MARKDOWN_V2


def _build_categories(chat_id: int, *, user_id: int | None = None):
    sf, lang = _user_storefront(chat_id), _user_lang(chat_id)
    all_rows = db.list_top_categories(sf)
    populated = [row for row in all_rows if row["product_count"] > 0]
    rows = populated or all_rows
    category = db.get_category_pref(user_id or chat_id, sf)
    title = f"{t('categories_title', lang)} — {escape_md_v2(_storefront_display(sf, lang))}"
    if category:
        title += f"\n\n{_category_scope(category, lang)}"
    buttons = [
        [InlineKeyboardButton(f"{r['name']} ({r['product_count']})", callback_data=f"cat:{r['id']}:0")]
        for r in rows
    ]
    if not populated:
        key = "refresh_source_blocked" if _source_blocked(sf) else "categories_empty"
        title += f"\n\n{_text(key, lang, store_name=_storefront_display(sf, lang))}"
        buttons.extend([
            [_button("btn_storefront", "menu:storefront", lang)],
            [_button("btn_refresh_deals", "menu:discounts", lang)],
        ])
    if category:
        buttons.append([_button("btn_clear_category", f"catpref:clear:{category['id']}", lang)])
    return title, InlineKeyboardMarkup([*buttons, _home_row(lang)]), ParseMode.MARKDOWN_V2


def _publishing_menu_text_and_markup(lang: str = "fa") -> tuple[str, InlineKeyboardMarkup, ParseMode]:
    mode = _publish_mode()
    interval = config.AUTO_PUBLISH_INTERVAL_MINUTES
    if mode == "auto":
        header = t("pub_auto_header", lang, interval=interval)
        toggle_row = [InlineKeyboardButton(
            t("btn_pub_switch_manual", lang), callback_data="pub:manual",
        )]
    else:
        header = t("pub_manual_header", lang)
        toggle_row = [InlineKeyboardButton(
            t("btn_pub_switch_auto", lang), callback_data="pub:auto",
        )]

    body = t("pub_menu_body", lang, header=header, interval=interval)
    if config.TELEGRAM_CHANNEL_ID:
        rows = [[_button("btn_pub_now", "pub:now", lang)], toggle_row]
    else:
        body += f"\n\n{_text('pub_no_channel', lang)}"
        rows = [toggle_row] if mode == "auto" else []
    kb = InlineKeyboardMarkup([*rows, [_button("btn_admin_back_menu", "admin:menu", lang)]])
    return body, kb, ParseMode.MARKDOWN_V2





def _build_storefront_picker(chat_id: int):
    lang, active = _user_lang(chat_id), _user_storefront(chat_id)
    rows = [
        [InlineKeyboardButton(
            ("✓ " if item.code == active else "") + _storefront_display(item.code, lang),
            callback_data=_route_data("sf", item.code),
        )]
        for item in STOREFRONTS.values()
    ]
    prompt = t("storefront_picker_prompt", lang)
    selected = t("storefront_label", lang, storefront=escape_md_v2(_storefront_display(active, lang)))
    return f"{prompt}\n\n{selected}", InlineKeyboardMarkup([*rows, _home_row(lang)]), ParseMode.MARKDOWN_V2


# ---------- commands (thin wrappers around the builders) ----------

async def storefront_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup, mode = _build_storefront_picker(update.effective_chat.id)
    await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=mode)


async def categories_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text, markup, mode = _build_categories(chat_id, user_id=_category_user(update, chat_id))
    await update.effective_message.reply_text(
        text, reply_markup=markup, parse_mode=mode,
    )


async def top_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text, markup, mode = _build_top(chat_id, user_id=_category_user(update, chat_id))
    await update.effective_message.reply_text(
        text, reply_markup=markup, parse_mode=mode,
        disable_web_page_preview=True,
    )


async def outlet_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text, markup, mode = _build_top(chat_id, outlet_only=True, user_id=_category_user(update, chat_id))
    await update.effective_message.reply_text(
        text, reply_markup=markup, parse_mode=mode,
        disable_web_page_preview=True,
    )


async def _start_search(chat, context: ContextTypes.DEFAULT_TYPE, send):
    chat_id = chat.id
    lang = _user_lang(chat_id)
    storefront = _user_storefront(chat_id)
    key = "search_prompt" if chat.type == ChatType.PRIVATE else "search_group_hint"
    prompt = await send(
        f"{t('storefront_label', lang, storefront=escape_md_v2(_storefront_display(storefront, lang)))}"
        f"\n\n{_text(key, lang)}",
        parse_mode=ParseMode.MARKDOWN_V2,
        reply_markup=InlineKeyboardMarkup([[_button("btn_cancel", "menu:home", lang)]]),
    )
    context.user_data[("search", chat_id)] = (time.monotonic() + _SEARCH_TIMEOUT, prompt.message_id)


async def _send_search_results(message, chat_id: int, term: str, *, user_id: int | None = None):
    lang, sf = _user_lang(chat_id), _user_storefront(chat_id)
    scope = t("storefront_label", lang, storefront=escape_md_v2(_storefront_display(sf, lang)))
    category = db.get_category_pref(user_id or chat_id, sf)
    if len(term) > 120:
        body = _text("search_too_long", lang)
    else:
        products = db.search_products(sf, term, limit=config.DIGEST_TOP_N,
                                      category_id=category["id"] if category else None)
        body = format_product_list(
            products,
            title=t("search_query_heading", lang, term=term),
            empty_msg=_text("search_no_match", lang, term=term),
            lang=lang,
            group_by_category=True,
        )
        body = _with_saved_notice(sf, lang, products, body)
    markup = InlineKeyboardMarkup([
        [_button("btn_search_again", "menu:search", lang), _button("btn_storefront", "menu:storefront", lang)],
        [_button("btn_categories", "menu:categories", lang)],
        _home_row(lang),
    ])
    await message.reply_text(
        "\n\n".join(filter(None, (scope, _category_scope(category, lang), body))),
        parse_mode=ParseMode.MARKDOWN_V2,
        reply_markup=markup, disable_web_page_preview=True,
    )


async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    term = " ".join(context.args or []).strip()
    if not term:
        await _start_search(update.effective_chat, context, update.effective_message.reply_text)
        return
    context.user_data.pop(("search", chat_id), None)
    await _send_search_results(update.effective_message, chat_id, term, user_id=_category_user(update, chat_id))


async def _clear_search_on_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data is not None:
        context.user_data.pop(("search", update.effective_chat.id), None)


async def search_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    key = ("search", chat.id)
    if key not in context.user_data:
        return
    expires, prompt_id = context.user_data[key]
    message = update.effective_message
    if chat.type != ChatType.PRIVATE:
        reply = message.reply_to_message
        if not reply or reply.message_id != prompt_id:
            return

    term = (message.text or "").strip()
    if not term:
        return
    del context.user_data[key]
    if expires < time.monotonic():
        lang = _user_lang(chat.id)
        await message.reply_text(
            t("search_expired", lang),
            reply_markup=InlineKeyboardMarkup([
                [_button("btn_search_again", "menu:search", lang)], _home_row(lang),
            ]),
        )
        return
    await _send_search_results(message, chat.id, term, user_id=_category_user(update, chat.id))


async def _execute_discounts(bot, chat_id: int, query=None, *, user_id: int | None = None):
    sf, lang = _user_storefront(chat_id), _user_lang(chat_id)
    category = db.get_category_pref(user_id or chat_id, sf)
    store_name = _storefront_display(sf, lang)
    status_message = None

    async def show(text, markup=None):
        nonlocal status_message
        if query is not None:
            await _edit(query, text, markup)
        elif status_message is not None:
            await status_message.edit_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2,
                                           disable_web_page_preview=True)
        else:
            status_message = await bot.send_message(
                chat_id=chat_id, text=text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2,
                disable_web_page_preview=True,
            )

    failed = False
    if _cooling_down(sf):
        failed = True
    elif _cached(sf):
        result_key = "refresh_cached"
    else:
        source, slots = _refresh_limits(sf)
        queued = source.locked() or slots.locked()
        await show(_text("refresh_queued" if queued else "refresh_active", lang, store_name=store_name))
        async with source:
            if _cooling_down(sf):
                failed = True
            elif _cached(sf):
                result_key = "refresh_cached"
            else:
                async with slots:
                    if queued:
                        await show(_text("refresh_active", lang, store_name=store_name))
                    failed = not await _scrape_with_status(sf)
                if not failed:
                    _spawn_channel_firehose(bot)
                result_key = "refresh_fresh"

    products = db.top_discounts(sf, limit=config.DIGEST_TOP_N, category_id=category["id"] if category else None)
    if failed and _failure(sf).get("reason") == "sales_suspended":
        result_key = "sales_suspended"
    elif failed and _source_blocked(sf):
        result_key = "refresh_source_blocked"
    elif failed:
        result_key = "refresh_saved" if products else "refresh_failed_empty"
    if not failed and sf in ("notino_it", "trendyol_uae", "banggood_global"):
        today = datetime.now(timezone.utc).date().isoformat()
        key = "notino:updated" if sf == "notino_it" else "daily:" + sf + ":updated"
        if db.get_setting(key) == today:
            result_key = "refresh_daily_sample"
    seconds = max(0, int(time.time() - _last_scrape_at.get(sf, time.time())))
    status = _text(result_key, lang, store_name=store_name, seconds=seconds)
    if products:
        if failed:
            status = _saved_status(sf, lang, products)
        body = format_product_list(products, lang=lang)
    elif not failed:
        body = _text("refresh_no_deals", lang)
    else:
        body = ""
    await show("\n\n".join(filter(None, (status, _category_scope(category, lang), body))),
               _deal_markup(lang, retry=failed))


async def discounts_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Trigger an on-demand scrape (rate-limited) then show top results."""
    chat_id = update.effective_chat.id
    context.application.create_task(
        _execute_discounts(context.bot, chat_id, user_id=_category_user(update, chat_id)), update=update,
    )


def _digest_view(chat_id: int):
    lang = _user_lang(chat_id)
    active = db.is_subscribed(chat_id)
    zone = timezone.utc.tzname(None)
    time_label = f"{config.DAILY_DIGEST_HOUR:02d}:{config.DAILY_DIGEST_MINUTE:02d}"
    status = _text("digest_on" if active else "digest_off", lang)
    schedule = _text("digest_schedule", lang, time=time_label, zone=zone)
    label = "btn_digest_off" if active else "btn_digest_on"
    action = "menu:digest-off" if active else "menu:digest-on"
    return f"{status}\n{schedule}", InlineKeyboardMarkup([
        [_button(label, action, lang)], [_button("btn_settings", "menu:settings", lang), *_home_row(lang)],
    ])


async def subscribe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    db.add_subscriber(chat_id)
    text, markup = _digest_view(chat_id)
    await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2)


async def unsubscribe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    db.remove_subscriber(chat_id)
    text, markup = _digest_view(chat_id)
    await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2)


async def _publish_now(bot, chat_id: int, show):
    lang = _user_lang(chat_id)
    if not config.TELEGRAM_CHANNEL_ID:
        await show(_text("pub_no_channel", lang))
        return
    if _channel_lock.locked():
        await show(t("pub_in_progress", lang))
        return

    async with _channel_lock:
        threshold = config.CHANNEL_MIN_DISCOUNT_PCT
        candidates = channel.pending_deals(threshold)
        if not candidates:
            await show(_text("pub_none_pending", lang, pct=threshold))
            return

        await show(_text("pub_starting", lang, count=len(candidates), pct=threshold), in_progress=True)
        try:
            posted = await channel.post_qualifying_deals(bot)
        except Exception:
            logger.exception("Publish failed")
            await show(_text("pub_outcome_failed", lang))
            return
        pending = len(channel.pending_deals(threshold))
        if not posted and pending:
            await show(_text("pub_outcome_failed", lang))
        else:
            await show(_text("pub_result", lang, posted=posted, pending=pending))


async def publish_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only. Publish the channel queue."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    status = None
    async def show(text, *, in_progress=False):
        nonlocal status
        markup = None if in_progress else InlineKeyboardMarkup([
            [_button("btn_admin_publishing", "menu:publish", lang), _button("btn_admin_back_menu", "admin:menu", lang)],
        ])
        if status is None:
            status = await update.effective_message.reply_text(
                text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2,
            )
        else:
            await status.edit_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2)

    context.application.create_task(_publish_now(context.bot, chat_id, show), update=update)


# ---------- Admin Store & Auth Commands ----------

def _store_form_markup(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("btn_admin_templates", "admin:samples", lang)],
        [_button("btn_admin_back_stores", "admin:stores", lang)],
    ])


def _web_url(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in ("https", "http") and bool(parts.hostname)
    except ValueError:
        return False


async def addstore_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only. Add or update a dynamic store from a JSON configuration."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    message = update.effective_message
    if not _is_admin(chat_id):
        await message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    async def explain(text):
        await message.reply_text(text, reply_markup=_store_form_markup(lang), parse_mode=ParseMode.MARKDOWN_V2)

    parts = (message.text or "").split(None, 1)
    if len(parts) < 2:
        await explain(t("addstore_usage", lang))
        return
    try:
        data = json.loads(parts[1])
    except json.JSONDecodeError as exc:
        await explain(_text("store_invalid_json", lang, line=exc.lineno, column=exc.colno))
        return
    if not isinstance(data, dict):
        await explain(_text("store_invalid_payload", lang))
        return

    required = ("code", "display_name", "flow_type", "base_url", "currency", "storefront_code", "config")
    missing = [key for key in required if key not in data or data[key] is None or data[key] == ""]
    if missing:
        await explain(_text("store_missing_fields", lang, fields=", ".join(missing)))
        return
    flow = data["flow_type"]
    if flow not in ("api", "header"):
        await explain(_text("store_invalid_flow", lang))
        return

    code, storefront = str(data["code"]).strip(), str(data["storefront_code"]).strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", code) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", storefront):
        await explain(_text("store_invalid_id", lang))
        return

    existing = db.list_dynamic_stores(enabled_only=False)
    if code in _STATIC_CODES or storefront in _STATIC_STOREFRONTS or any(
        item["storefront_code"] == storefront and item["code"] != code for item in existing
    ):
        await explain(_text("store_conflicting_id", lang))
        return

    cfg = data["config"]
    fields = cfg.get("fields") if isinstance(cfg, dict) else None
    if (not _web_url(data["base_url"]) or not isinstance(data["display_name"], str)
            or not data["display_name"].strip() or not re.fullmatch(r"[a-zA-Z]{2,5}", str(data["currency"]).strip())):
        await explain(_text("store_invalid_details", lang))
        return
    if (not isinstance(cfg, dict) or not _web_url(cfg.get("list_url"))
            or not isinstance(fields, dict) or not all(isinstance(fields.get(key), str) and fields[key].strip()
                                                      for key in ("name", "product_id", "url"))):
        await explain(_text("store_invalid_config", lang))
        return

    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        await explain(_text("store_invalid_enabled", lang))
        return
    details = {
        "code": code, "display_name": data["display_name"].strip(),
        "base_url": data["base_url"].strip(), "currency": str(data["currency"]).strip().upper(),
        "storefront_code": storefront,
    }
    store_type = GenericAPIStore if flow == "api" else GenericHeaderStore
    try:
        store_type(**details, config=cfg)
    except (ValueError, KeyError, TypeError, JSONPathError) as exc:
        logger.info("Invalid mapping for store %s: %s", code, exc)
        await explain(_text("store_invalid_mapping", lang))
        return
    db.upsert_dynamic_store(
        **details, flow_type=flow, config_json=json.dumps(cfg),
        enabled=enabled, created_by=None,
    )
    refresh_dynamic_stores()
    detail, markup, mode = _build_store_detail(code, lang)
    saved = t("store_saved_success", lang, code=escape_md_v2(code))
    await message.reply_text(f"{saved}\n\n{detail}", reply_markup=markup, parse_mode=mode)


def _delete_prompt(chat_id: int, code: str, context):
    lang = _user_lang(chat_id)
    store = db.get_dynamic_store(code)
    if not store:
        return _build_store_detail(code, lang)[:2]

    token = secrets.token_urlsafe(9)
    context.user_data[("delete_store", chat_id)] = (
        token, code, store["updated_at"], time.monotonic() + _DELETE_TIMEOUT,
    )
    text = _text("store_delete_prompt", lang, name=store["display_name"], code=code)
    markup = InlineKeyboardMarkup([
        [_button("btn_confirm_delete", f"admin:confirm:{token}", lang)],
        [_button("btn_cancel", f"admin:cancel:{token}", lang)],
    ])
    return text, markup


async def delstore_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin-only. Show a confirmation before deleting a dynamic store."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    if not _is_admin(chat_id):
        await update.effective_message.reply_text(t("admin_only_error", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return
    if not context.args:
        await update.effective_message.reply_text(t("delstore_usage", lang), parse_mode=ParseMode.MARKDOWN_V2)
        return

    text, markup = _delete_prompt(chat_id, context.args[0].strip(), context)
    await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2)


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
        "storefront_code": "dummy_us",
        "config": {
            "list_url": "https://dummyjson.com/products?limit=100",
            "response_items_path": "$.products[*]",
            "fields": {
                "product_id": "$.id",
                "name": "$.title",
                "url": "$.thumbnail",
                "image_url": "$.thumbnail",
                "price": "$.price",
                "original_price": "$.price",
                "discount_pct": "$.discountPercentage",
                "brand": "$.brand",
            },
        },
    }

    sample_header = {
        "code": "myshop",
        "display_name": "My Shop",
        "flow_type": "header",
        "base_url": "https://myshop.com",
        "currency": "EUR",
        "storefront_code": "myshop_eu",
        "config": {
            "list_url": "https://myshop.com/api/deals",
            "response_items_path": "$.items[*]",
            "headers": {"User-Agent": "Mozilla/5.0 ...", "Accept-Language": "de-DE"},
            "cookies": {"session": "abc123"},
            "fields": {
                "product_id": "$.sku",
                "name": "$.title",
                "url": "$.url",
                "image_url": "$.image",
                "price": "$.price.now",
                "original_price": "$.price.was",
                "discount_pct": "$.discount",
            },
            "pagination": {"param": "page", "start": 1, "max": 5},
        },
    }

    text = (
        f"{_text('store_templates_intro', lang)}\n\n"
        "*API*\n"
        f"```json\n{json.dumps(sample_api, indent=2)}\n```\n\n"
        "*Header*\n"
        f"```json\n{json.dumps(sample_header, indent=2)}\n```"
    )
    markup = InlineKeyboardMarkup([
        [_button("btn_admin_add_guide", "admin:add_guide", lang)],
        [_button("btn_admin_back_stores", "admin:stores", lang)],
    ])
    query = update.callback_query
    if query is not None:
        await _edit(query, text, markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.MARKDOWN_V2)


# Brute-force protection for /admin_login
_MAX_LOGIN_ATTEMPTS = 5
_LOCKOUT_WINDOW_SECONDS = 900  # 15 minutes
_LOGIN_ATTEMPTS: dict[int, list[float]] = {}


def _check_login_rate_limit(chat_id: int) -> tuple[bool, int]:
    """Check if chat_id has exceeded login attempts.
    Returns (is_allowed, remaining_cooldown_seconds).
    """
    now = time.time()
    attempts = _LOGIN_ATTEMPTS.get(chat_id, [])
    valid_attempts = [t for t in attempts if now - t < _LOCKOUT_WINDOW_SECONDS]
    _LOGIN_ATTEMPTS[chat_id] = valid_attempts
    if len(valid_attempts) >= _MAX_LOGIN_ATTEMPTS:
        oldest = valid_attempts[0]
        cooldown = int(_LOCKOUT_WINDOW_SECONDS - (now - oldest))
        return False, max(1, cooldown)
    return True, 0


def _record_failed_login(chat_id: int) -> None:
    now = time.time()
    attempts = _LOGIN_ATTEMPTS.get(chat_id, [])
    attempts.append(now)
    _LOGIN_ATTEMPTS[chat_id] = attempts


def _clear_login_attempts(chat_id: int) -> None:
    _LOGIN_ATTEMPTS.pop(chat_id, None)


async def admin_login_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Claim admin status in chat using the configured admin password."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)

    # 1. Purge the message containing the password from Telegram chat for security
    try:
        if update.effective_message:
            await update.effective_message.delete()
    except Exception as e:
        logger.debug(f"Could not delete admin login message: {e}")

    # 2. Check brute-force lockout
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

    # 3. Require strong admin password (min 8 chars) if configured
    admin_pw = (config.ADMIN_PASSWORD or "").strip()
    if not admin_pw or len(admin_pw) < 8:
        logger.warning(
            "ADMIN_PASSWORD is empty or too short (< 8 chars). In-chat /admin_login is disabled. Use ADMIN_CHAT_IDS."
        )
        disabled_msg = _text("admin_login_disabled", lang)
        await update.effective_chat.send_message(disabled_msg, parse_mode=ParseMode.MARKDOWN_V2)
        return

    # 4. Constant-time comparison to prevent timing attacks
    if hmac.compare_digest(password, admin_pw):
        _clear_login_attempts(chat_id)
        admin_user = db.get_user_by_email("admin@bot.local")
        if not admin_user:
            admin_id = db.create_user("admin@bot.local", "in_bot_admin", role="admin")
        else:
            admin_id = admin_user["id"]
        db.link_chat_to_user(chat_id, admin_id)

        # Instantly transform to Admin View!
        text, kb, mode = _admin_menu_text_and_markup(lang)
        user_name = update.effective_user.first_name or ("مدیر" if lang == "fa" else "Admin")
        await update.effective_chat.send_message(
            f"{t('admin_login_success', lang)}\\n\\n"
            f"*Welcome, Administrator {escape_md_v2(user_name)}*\\n\\n" + text,
            reply_markup=kb,
            parse_mode=mode,
        )
    else:
        _record_failed_login(chat_id)
        remaining_attempts = max(0, _MAX_LOGIN_ATTEMPTS - len(_LOGIN_ATTEMPTS.get(chat_id, [])))
        warn = (
            f"\\n\\n_Remaining attempts: {remaining_attempts}_"
            if lang != "fa"
            else f"\\n\\n_تلاش‌های باقیمانده: {remaining_attempts}_"
        )
        await update.effective_chat.send_message(
            f"{t('admin_login_invalid', lang)}{warn if remaining_attempts > 0 else ''}",
            parse_mode=ParseMode.MARKDOWN_V2
        )


async def admin_logout_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Demote current chat back to regular customer mode."""
    chat_id = update.effective_chat.id
    lang = _user_lang(chat_id)
    context.user_data.pop(("delete_store", chat_id), None)
    if chat_id in config.ADMIN_CHAT_IDS:
        await update.effective_message.reply_text(
            t("admin_managed_access", lang),
            reply_markup=_customer_keyboard(is_admin=True, lang=lang),
        )
        return
    from db.sqlite_backend import _conn
    with _conn() as c:
        c.execute("DELETE FROM chat_links WHERE chat_id = ?", (chat_id,))
    await update.effective_message.reply_text(
        t("admin_logged_out", lang),
        reply_markup=_customer_keyboard(is_admin=False, lang=lang),
        parse_mode=ParseMode.MARKDOWN_V2,
    )


# ---------- callback query (buttons) ----------

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data = q.data or ""
    if q.message is None:
        await q.answer()
        return
    chat_id = q.message.chat_id
    lang = _user_lang(chat_id)
    if isinstance(q.message, InaccessibleMessage):
        await q.answer(t("stale_message", lang), show_alert=True)
        return

    if data.startswith(("admin:", "pub:")) or data == "menu:publish":
        if not _is_admin(chat_id):
            await q.answer(t("admin_callback_denied", lang), show_alert=True)
            return
    await q.answer()

    user_data = getattr(context, "user_data", None)
    if user_data is not None and data != "menu:search":
        user_data.pop(("search", chat_id), None)

    if data.startswith("lang:"):
        chosen = data[len("lang:"):]
        if chosen in ("fa", "en"):
            db.set_language_pref(chat_id, chosen)
            text, markup, mode = _home_content(chat_id, q.from_user.first_name, t("lang_changed", chosen))
            await _edit(q, text, markup, mode)
        return

    if data.startswith("menu:"):
        await _handle_menu(update, context, chat_id, data[5:])
        return

    if data.startswith("pub:"):
        await _handle_publish_action(context, q, chat_id, data[4:])
        return

    if data.startswith("admin:"):
        await _handle_admin_action(context, update, chat_id, data[6:])
        return

    if data.startswith("sf:"):
        selected = _route_value("sf", data[3:], STOREFRONTS)
        code = LEGACY_STOREFRONT_CODES.get(selected, selected)
        if code not in STOREFRONTS:
            prompt, markup, mode = _build_storefront_picker(chat_id)
            await _edit(q, f"{_text('storefront_unavailable', lang)}\n\n{prompt}", markup, mode)
            return

        db.set_storefront_pref(chat_id, code)
        msg = t("storefront_switched", lang, storefront=escape_md_v2(_storefront_display(code, lang)))
        markup = InlineKeyboardMarkup([
            [_button("btn_top_deals", "menu:top", lang), _button("btn_categories", "menu:categories", lang)],
            [_button("btn_storefront", "menu:storefront", lang), *_home_row(lang)],
        ])
        await _edit(q, msg, markup)
        return

    if data.startswith("cat:"):
        parts = data.split(":")
        if len(parts) in (2, 3) and all(part.isascii() and part.isdecimal() for part in parts[1:]):
            await _render_category(q, int(parts[1]), int(parts[2]) if len(parts) == 3 else 0,
                                   user_id=_category_user(update, chat_id))
            return

    if data.startswith("catpref:"):
        action, _, target = data[len("catpref:"):].partition(":")
        user_id, sf = _category_user(update, chat_id), _user_storefront(chat_id)
        saved = (
            action in ("set", "clear") and target.isascii() and target.isdecimal() and int(target) < 2**63
            and db.set_category_pref(user_id, sf, int(target), clear=action == "clear")
        )
        text, markup, mode = _build_categories(chat_id, user_id=user_id)
        if not saved:
            text = f"{_text('category_stale', lang)}\n\n{text}"
        await _edit(q, text, markup, mode)
        return

    if data.startswith("catnav:"):
        target = data[len("catnav:"):]
        user_id = _category_user(update, chat_id)
        if target.isascii() and target.isdecimal():
            await _render_category(q, int(target), 0, user_id=user_id)
        else:
            await _edit(q, *_build_categories(chat_id, user_id=user_id))
        return

    await _edit(q, _text("stale_button", lang), InlineKeyboardMarkup([_home_row(lang)]))


async def _handle_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int, action: str) -> None:
    q = update.callback_query
    lang = _user_lang(chat_id)
    user_id = _category_user(update, chat_id)
    if action == "home":
        if not db.get_language_pref(chat_id):
            await _edit(q, t("lang_picker_prompt", "fa"), _language_keyboard())
        else:
            await _edit(q, *_home_content(chat_id, q.from_user.first_name))
    elif action in ("top", "outlet"):
        await _edit(q, *_build_top(chat_id, outlet_only=action == "outlet", user_id=user_id))
    elif action == "categories":
        await _edit(q, *_build_categories(chat_id, user_id=user_id))
    elif action == "storefront":
        await _edit(q, *_build_storefront_picker(chat_id))
    elif action == "language":
        await _edit(q, t("lang_picker_prompt", "fa"), _language_keyboard(lang))
    elif action == "settings":
        markup = InlineKeyboardMarkup([
            [_button("btn_language", "menu:language", lang)],
            [_button("btn_digest", "menu:digest", lang)],
            _home_row(lang),
        ])
        await _edit(q, _text("settings_title", lang), markup)
    elif action in ("digest", "digest-on", "digest-off"):
        if action == "digest-on":
            db.add_subscriber(chat_id)
        elif action == "digest-off":
            db.remove_subscriber(chat_id)
        await _edit(q, *_digest_view(chat_id))
    elif action == "discounts":
        context.application.create_task(_execute_discounts(context.bot, chat_id, q, user_id=user_id), update=update)
    elif action == "search":
        await _start_search(q.message.chat, context, q.message.reply_text)
    elif action == "publish":
        await _edit(q, *_publishing_menu_text_and_markup(lang))
    else:
        await _edit(q, _text("stale_button", lang), InlineKeyboardMarkup([_home_row(lang)]))


async def _handle_publish_action(context, query, chat_id: int, action: str) -> None:
    lang = _user_lang(chat_id)

    if action == "now":
        async def show(text, *, in_progress=False):
            if in_progress:
                await _edit(query, text)
            else:
                status, markup, mode = _publishing_menu_text_and_markup(lang)
                await _edit(query, f"{text}\n\n{status}", markup, mode)

        context.application.create_task(_publish_now(context.bot, chat_id, show))
    elif action in _PUBLISH_MODES:
        if action == "manual" or config.TELEGRAM_CHANNEL_ID:
            _set_publish_mode(action)
        await _edit(query, *_publishing_menu_text_and_markup(lang))


def _refresh_limits(code):
    global _refresh_loop, _scrape_lock, _http_slots
    loop = asyncio.get_running_loop()
    if loop is not _refresh_loop:
        _refresh_loop = loop
        _scrape_lock = asyncio.Lock()
        _http_slots = asyncio.Semaphore(2)
        _source_locks.clear()
    store = STOREFRONTS[code].store_code
    source = "dealoasis" if store in _deal_oasis else store
    if store in {"n11", "hepsiburada"}:
        source = "indirim"
    return _source_locks.setdefault(source, asyncio.Lock()), (
        _scrape_lock if store in _browser_stores else _http_slots
    )


def _cached(code):
    last = _last_scrape_at.get(code)
    return last is not None and 0 <= time.time() - last < config.SCRAPE_CACHE_SECONDS


def _failure(code):
    # Persist backoff across restarts without storing response bodies or URLs.
    return json.loads(db.get_setting("refresh_failure:" + code) or "{}")


def _cooling_down(code):
    return time.time() < _failure(code).get("until", 0)


def _source_blocked(code):
    state = _failure(code)
    return state.get("blocked", False) and time.time() < state["until"]


def _with_saved_notice(code, lang, products, body):
    if products and _failure(code):
        return _saved_status(code, lang, products) + "\n\n" + body
    return body


def _saved_status(code, lang, products):
    label = _text("refresh_saved", lang, store_name=_storefront_display(code, lang))
    if _source_blocked(code):
        label = _text("refresh_source_blocked", lang, store_name=_storefront_display(code, lang)) + "\n" + label
    newest = max((p.get("last_seen") or "" for p in products), default="")
    if newest:
        try:
            checked = datetime.fromisoformat(newest).astimezone(timezone.utc)
        except ValueError:
            return label
        label += "\n" + _text("last_product_seen", lang, date=checked.strftime("%Y-%m-%d %H:%M"))
    return label


async def _scrape_with_status(code: str, *, max_pages: int | None = None) -> bool:
    if code not in STOREFRONTS or _cooling_down(code):
        return False
    blocked = False
    retry_after = 0
    try:
        timeout = (config.BROWSER_REFRESH_TIMEOUT if STOREFRONTS[code].store_code in _browser_stores
                   else config.HTTP_REFRESH_TIMEOUT)
        result = await asyncio.wait_for(scrape_storefront(
            code, max_pages_per_category=config.MAX_PAGES_PER_CATEGORY if max_pages is None else max_pages,
            concurrency=config.SCRAPER_CONCURRENCY,
        ), timeout=timeout)
        reason = result.get("error")
        if not reason:
            if _failure(code):
                db.set_setting("refresh_failure:" + code, "")
            _last_scrape_at[code] = time.time()
            return True
        blocked = reason in {"risk_challenge", "edge_blocked"}
    except EdgeBlocked:
        blocked, reason = True, "edge_blocked"
    except HTTPStatusError as error:
        status = error.response.status_code
        blocked, reason = status in (403, 429), f"http_{status}"
        retry_after = retry_delay(error.response.headers.get("Retry-After")) or 0
    except asyncio.TimeoutError:
        reason = "timeout"
    except Exception as error:
        reason = type(error).__name__
        logger.exception("Scrape failed for %s", code)

    _last_scrape_at.pop(code, None)
    failures = min(8, _failure(code).get("failures", 0) + 1)
    base = max(60, config.SCRAPE_CACHE_SECONDS) if blocked else 60
    delay = max(retry_after, min(3600, base * 2 ** (failures - 1)))
    if reason == "sales_suspended":
        delay = 12 * 3600
    db.set_setting("refresh_failure:" + code, json.dumps({
        "reason": reason, "failures": failures, "blocked": blocked, "until": time.time() + delay,
    }))
    logger.warning("%s refresh failed (%s), next attempt in %.0fs", code, reason, delay)
    return False


async def _refresh_one(code, started, *, startup=False):
    if code not in STOREFRONTS:
        return False
    source, slots = _refresh_limits(code)
    async with source, slots:
        if code not in STOREFRONTS:
            return False
        if _last_scrape_at.get(code, 0) >= started:
            return True
        if startup:
            if db.top_discounts(code, limit=1):
                return True
            return await _scrape_with_status(code, max_pages=min(config.MAX_PAGES_PER_CATEGORY, 1))
        return await _scrape_with_status(code)


async def _scrape_all() -> tuple[int, list[str]]:
    # Workers take one store at a time so an interactive request never queues
    # behind the entire catalogue. Browser and HTTP workloads progress separately.
    started = time.time()
    codes = tuple(STOREFRONTS)
    browser = [c for c in codes if STOREFRONTS[c].store_code in _browser_stores]
    http = iter(c for c in codes if c not in browser)
    failed = set()

    async def worker(queue):
        for code in queue:
            try:
                if not await _refresh_one(code, started):
                    failed.add(code)
            except Exception:
                logger.exception("Catalogue worker failed for %s", code)
                failed.add(code)

    await asyncio.gather(worker(browser), worker(http), worker(http))
    return len(codes) - len(failed), [c for c in codes if c in failed]


async def _handle_admin_action(context, update, chat_id: int, action: str) -> None:
    global _scrape_all_running
    query = update.callback_query
    lang = _user_lang(chat_id)
    if action in ("menu", "back_main"):
        await _edit(query, *_admin_menu_text_and_markup(lang))
    elif action == "stores":
        await _edit(query, *_build_stores_list_keyboard(lang))
    elif action == "scrape_all":
        if _scrape_all_running:
            await query.message.reply_text(t("scrape_all_busy", lang))
            return
        _scrape_all_running = True

        async def run():
            try:
                await _edit(query, _text("scrape_all_progress", lang, count=len(STOREFRONTS)))
                ok, failed = await _scrape_all()
                if ok:
                    _spawn_channel_firehose(context.bot)
                status, markup, mode = _admin_menu_text_and_markup(lang)
                result = _text("scrape_all_result", lang, ok=ok, failed=len(failed))
                if failed:
                    result += "\n" + escape_md_v2(", ".join(_storefront_display(code, lang) for code in failed))
                await _edit(query, f"{result}\n\n{status}", markup, mode)
            finally:
                global _scrape_all_running
                _scrape_all_running = False

        context.application.create_task(run())
    elif action.startswith(("store:", "toggle:", "on:", "off:", "del:")):
        operation, code = action.split(":", 1)
        if code.startswith("~"):
            rows = db.list_dynamic_stores(enabled_only=False)
            code = _route_value(f"admin:{operation}", code, (row["code"] for row in rows))
        if operation == "del":
            await _edit(query, *_delete_prompt(chat_id, code, context))
            return
        store = db.get_dynamic_store(code)
        if store and operation in ("on", "off") and bool(store["enabled"]) != (operation == "on"):
            db.set_dynamic_store_enabled(code, operation == "on")
            refresh_dynamic_stores()
        await _edit(query, *_build_store_detail(code, lang))
    elif action.startswith(("confirm:", "cancel:")):
        operation, token = action.split(":", 1)
        key = ("delete_store", chat_id)
        pending = context.user_data.get(key)
        if pending and pending[0] == token:
            del context.user_data[key]
            _, code, updated_at, expires = pending
            if operation == "cancel":
                await _edit(query, *_build_store_detail(code, lang))
                return
            if expires >= time.monotonic() and db.delete_dynamic_store(code, updated_at=updated_at):
                refresh_dynamic_stores()
                result = t("store_deleted_success", lang, code=escape_md_v2(code))
            else:
                result = _text("store_delete_expired", lang)
        else:
            result = _text("store_delete_expired", lang)
        text, markup, mode = _build_stores_list_keyboard(lang)
        await _edit(query, f"{result}\n\n{text}", markup, mode)
    elif action == "reload":
        refresh_dynamic_stores()
        text, markup, mode = _admin_menu_text_and_markup(lang)
        await _edit(query, f"{t('registry_reloaded', lang)}\n\n{text}", markup, mode)
    elif action == "add_guide":
        await _edit(query, _text("store_add_guide", lang), _store_form_markup(lang))
    elif action == "samples":
        # The command and button share the same template renderer.
        await sample_store_cmd(update, context)
    elif action == "customer_view":
        sf = _storefront_display(_user_storefront(chat_id), lang)
        text = t("customer_view_preview_text", lang, storefront=escape_md_v2(sf))
        await _edit(query, text, _customer_keyboard(True, lang, admin_preview=True))


async def _render_category(query, cat_id: int, page: int, *, user_id: int):
    chat_id = query.message.chat_id
    lang, sf = _user_lang(chat_id), _user_storefront(chat_id)
    category = db.get_category(cat_id) if cat_id < 2**63 else None
    if not category or category["storefront"] != sf:
        text, markup, mode = _build_categories(chat_id, user_id=user_id)
        await _edit(query, f"{_text('category_stale', lang)}\n\n{text}", markup, mode)
        return

    total = db.count_products_in_category(cat_id)
    page_size = min(20, max(1, config.PAGE_SIZE))
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, total_pages - 1)
    products = db.products_in_category(cat_id, offset=page * page_size, limit=page_size)
    title = category["breadcrumb"]
    storefront = _storefront_display(sf, lang)
    heading = f"{title} · {storefront}"
    if total_pages > 1:
        heading += " · " + t("category_position", lang, page=page + 1, total=total_pages)
    empty = t("category_no_products", lang, title=escape_md_v2(title))
    body = format_product_list(products, title=heading, empty_msg=empty, lang=lang)
    body = _with_saved_notice(sf, lang, products, body)
    nav = []
    if page > 0:
        nav.append(_button("btn_prev", f"cat:{cat_id}:{page - 1}", lang))
    if page + 1 < total_pages:
        nav.append(_button("btn_next", f"cat:{cat_id}:{page + 1}", lang))

    rows = [nav] if nav else []
    children = db.list_child_categories(cat_id)
    rows.extend(
        [InlineKeyboardButton(row["name"], callback_data=f"cat:{row['id']}:0")]
        for row in children[page * page_size:(page + 1) * page_size]
    )
    selected = db.get_category_pref(user_id, sf)
    if selected and selected["id"] == cat_id:
        rows.append([_button("btn_clear_category", f"catpref:clear:{cat_id}", lang)])
    else:
        rows.append([_button("btn_set_category", f"catpref:set:{cat_id}", lang)])
    if not products:
        rows.append([_button("btn_storefront", "menu:storefront", lang)])
    parent = category["parent_id"]
    back = f"cat:{parent}:0" if parent is not None else "catnav:root"
    rows.append([_button("btn_back_categories", back, lang), *_home_row(lang)])
    await _edit(query, body, InlineKeyboardMarkup(rows))


# ---------- auto-publish worker ----------

async def initial_catalog_refresh_job(context: ContextTypes.DEFAULT_TYPE):
    """Give storefronts their first deals shortly after the bot starts."""
    started = time.time()
    for code in tuple(STOREFRONTS):
        if not db.top_discounts(code, limit=1):
            await _refresh_one(code, started, startup=True)


async def auto_publish_job(context: ContextTypes.DEFAULT_TYPE):
    """
    Repeating job. Scrapes every registered storefront and drains the channel
    queue when publish_mode='auto'. No-ops in manual mode so the admin can
    toggle without touching the scheduler — the next tick just skips.
    """
    if _publish_mode() != "auto":
        return
    logger.info("Auto-publish tick: refreshing all storefronts")
    await _scrape_all()
    try:
        async with _channel_lock:
            if _publish_mode() != "auto":
                return
            posted = await channel.post_qualifying_deals(context.bot)
        logger.info("Auto-publish tick: posted %d product(s)", posted)
    except Exception:
        logger.exception("Auto-publish channel drain failed")


async def scheduled_catalog_job(context: ContextTypes.DEFAULT_TYPE):
    """Refresh the bot catalog at the configured interval in both channel modes."""
    if _publish_mode() == "auto":
        await auto_publish_job(context)
    else:
        await _scrape_all()


# ---------- daily digest ----------

async def daily_digest_job(context: ContextTypes.DEFAULT_TYPE):
    logger.info("Running daily digest job")
    _, failed = await _scrape_all()

    for sub in db.list_subscribers():
        chat_id = sub["chat_id"]
        lang = _user_lang(chat_id)
        sf = LEGACY_STOREFRONT_CODES.get(sub["storefront_pref"], sub["storefront_pref"])
        if sf not in STOREFRONTS:
            sf = _user_storefront(chat_id)
        category = db.get_category_pref(chat_id, sf)
        products = db.top_discounts(sf, limit=config.DIGEST_TOP_N,
                                   category_id=category["id"] if category else None)
        title = t("daily_digest_header", lang, storefront=_storefront_display(sf, lang))
        empty = t("no_deals_found", lang)
        text = format_product_list(
            products, title=title, empty_msg=f"*{escape_md_v2(title)}*\n\n{empty}", lang=lang,
        )
        if category:
            text = f"{_category_scope(category, lang)}\n\n{text}"
        if sf in failed:
            warning = (_saved_status(sf, lang, products) if products else
                       _text("refresh_failed_empty", lang, store_name=_storefront_display(sf, lang)))
            text = f"{warning}\n\n{text}"
        try:
            await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=InlineKeyboardMarkup([
                    [_button("btn_digest", "menu:digest", lang)], _home_row(lang),
                ]),
                parse_mode=ParseMode.MARKDOWN_V2,
                disable_web_page_preview=True,
            )
        except Exception:
            logger.exception("Digest send failed for %s", chat_id)
        await asyncio.sleep(0.05)

    if _publish_mode() == "auto":
        try:
            async with _channel_lock:
                if _publish_mode() == "auto":
                    await channel.post_qualifying_deals(context.bot)
        except Exception:
            logger.exception("Channel firehose failed during daily digest")


# ---------- entry ----------

def _build_application() -> Application:
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("language", language_cmd))
    app.add_handler(CommandHandler("lang", language_cmd))
    app.add_handler(CommandHandler("storefront", storefront_cmd))
    app.add_handler(CommandHandler("categories", categories_cmd))
    app.add_handler(CommandHandler("top", top_cmd))
    app.add_handler(CommandHandler("outlet", outlet_cmd))
    app.add_handler(CommandHandler("search", search_cmd))
    app.add_handler(CommandHandler("discounts", discounts_cmd))
    app.add_handler(CommandHandler("subscribe", subscribe_cmd))
    app.add_handler(CommandHandler("unsubscribe", unsubscribe_cmd))
    app.add_handler(CommandHandler("publish", publish_cmd))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("admin_login", admin_login_cmd))
    app.add_handler(CommandHandler("admin_logout", admin_logout_cmd))
    app.add_handler(CommandHandler("addstore", addstore_cmd))
    app.add_handler(CommandHandler("delstore", delstore_cmd))
    app.add_handler(CommandHandler("sample_store", sample_store_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, search_reply))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.COMMAND, _clear_search_on_command), group=-1)

    app.job_queue.run_once(initial_catalog_refresh_job, when=1, name="initial_catalog_refresh")
    app.job_queue.run_daily(
        daily_digest_job,
        time=dt_time(hour=config.DAILY_DIGEST_HOUR, minute=config.DAILY_DIGEST_MINUTE, tzinfo=timezone.utc),
        name="daily_discount_digest",
    )
    app.job_queue.run_repeating(
        scheduled_catalog_job,
        interval=config.AUTO_PUBLISH_INTERVAL_MINUTES * 60,
        first=config.AUTO_PUBLISH_INTERVAL_MINUTES * 60,
        name="auto_publish",
    )
    return app


def _load_env_stores_into_db() -> int:
    """
    Read `STORE_*` env vars, upsert each into `dynamic_stores`, and return
    the count. Called before `refresh_dynamic_stores()` so env-declared
    stores are live from the very first scraper call.
    """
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


def main():
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env (see .env.example).")

    db.init_db()
    _load_env_stores_into_db()
    refresh_dynamic_stores()

    logger.info("Initializing Pure Telegram Bot (Polling mode)...")
    app = _build_application()
    app.run_polling()


if __name__ == "__main__":
    main()

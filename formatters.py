"""
Telegram message rendering. All user-facing text uses MarkdownV2 — this is
the ONLY module that produces it, and every user-derived string flows
through `escape_md_v2`.

Telegram's MarkdownV2 requires escaping these chars in general text:
    _ * [ ] ( ) ~ ` > # + - = | { } . !
Inside `[link text](url)`, the URL must escape `)` and `\\`.
"""

from datetime import datetime, timezone
from typing import Iterable

from locales import t

_MDV2_SPECIAL = set(r"_*[]()~`>#+-=|{}.!\\")


def escape_md_v2(text: str) -> str:
    if not text:
        return ""
    return "".join("\\" + c if c in _MDV2_SPECIAL else c for c in text)


def escape_url(url: str) -> str:
    return url.replace("\\", "\\\\").replace(")", "\\)")


def _price_line(product: dict, lang: str) -> str:
    currency = (product.get("currency") or "")[:8]
    price = product.get("price")
    orig = product.get("original_price")
    if price is None:
        return escape_md_v2(t("price_unavailable", lang))

    # Isolate each Latin currency amount inside Persian messages.
    def amount(value):
        text = f"{value:,.2f} {currency}".strip()
        return escape_md_v2(f"\u2066{text}\u2069" if lang == "fa" else text)

    current = f"*{amount(price)}*"
    if product.get("storefront") == "notino_it" and orig is not None:
        basis = "recommended_price" if str(product.get("product_id")).startswith("Recommended:") else "highest_price"
        return f"{current} · {t(basis, lang)} {amount(orig)}"
    if (product.get("storefront") in ("lcwaikiki_tr", "hepsiburada_tr", "n11_tr")
            and str(product.get("product_id")).startswith(("lcw-cart:", "combup-cart:"))):
        current = t("cart_price", lang) + " " + current
    if product.get("storefront") == "pinduoduo_cn" and orig is not None:
        return (f"{t('pair_purchase', lang)} {current} · {t('solo_purchase', lang)} {amount(orig)}"
                f"\n{t('purchase_login', lang)}")
    return f"{current} · ~{amount(orig)}~" if orig is not None and orig > price else current


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def format_product(product: dict, lang: str = "fa", *, show_category: bool = True) -> str:
    """One product as a Telegram MarkdownV2 block."""
    name = _short(product.get("name") or t("unknown_product", lang), 80)
    breadcrumb = _short(product.get("category_breadcrumb") or "", 34)
    discount = product.get("discount_pct") or 0
    url = product.get("url") or ""

    header = f"*{escape_md_v2(name)}* · *\\-{discount}%*"
    details = [_price_line(product, lang)]
    if product.get("storefront") in ("shein_tr", "shein_uae") and product.get("last_seen"):
        try:
            seen = datetime.fromisoformat(product["last_seen"]).astimezone(timezone.utc)
        except ValueError:
            seen = None
        if seen and (datetime.now(timezone.utc) - seen).total_seconds() >= 86400:
            details.append(escape_md_v2(t("archived_price", lang, date=seen.date().isoformat())))
    footer = []
    if breadcrumb and show_category:
        footer.append(escape_md_v2(breadcrumb))
    if url.startswith(("https://", "http://")):
        link_label = escape_md_v2(t("link_view_site", lang))
        footer.append(f"[{link_label}]({escape_url(url)})")
    if footer:
        details.append(" · ".join(footer))
    return "\n".join([header, *details])


def format_product_list(
    products: list[dict],
    title: str = "",
    empty_msg: str = "",
    lang: str = "fa",
    *,
    group_by_category: bool = False,
) -> str:
    if not products:
        return empty_msg or t("no_deals_found", lang)
    if group_by_category:
        groups: dict[str, list[str]] = {}
        for product in products:
            category = product.get("category_breadcrumb") or t("uncategorized_deals", lang)
            groups.setdefault(category, []).append(format_product(product, lang=lang, show_category=False))
        body = "\n\n".join(
            "\n\n".join([f"📁 *{escape_md_v2(_short(category, 72))}*", *items])
            for category, items in groups.items()
        )
    else:
        body = "\n\n".join(format_product(p, lang=lang) for p in products)
    if title:
        return f"*{escape_md_v2(title)}*\n\n{body}"
    return body


def format_channel_caption(row: dict, store_display_name: str, lang: str = "fa") -> str:
    """
    MarkdownV2 caption for one channel post. Every user-derived string is
    escaped; static template chars (>, !, ., etc.) are pre-escaped inline.
    """
    name = _short(row.get("name") or t("unknown_product", lang), 80)
    brand = _short(row.get("brand") or "", 60)
    breadcrumb = _short(row.get("category_breadcrumb") or "", 90)
    store = _short(store_display_name, 65)
    pct = int(row.get("discount_pct") or 0)
    url = row.get("url") or ""
    outlet = bool(row.get("is_outlet"))

    head = t("outlet_badge", lang, pct=pct) if outlet else t("deal_badge", lang, pct=pct)
    lines = [head, f"*{escape_md_v2(name)}*"]
    if brand:
        lines.append(escape_md_v2(brand))
    lines.extend(["", _price_line(row, lang), f"🏬 {escape_md_v2(store)}"])
    if breadcrumb:
        lines.append(f"📁 {escape_md_v2(breadcrumb)}")
    if url.startswith(("https://", "http://")):
        link = escape_md_v2(t("link_open_store", lang, store=store))
        lines.extend(["", f"[{link}]({escape_url(url)})"])
    return "\n".join(lines)


def format_categories(rows: Iterable[dict], lang: str = "fa") -> str:
    suffix = escape_md_v2(t("items_count_suffix", lang))
    lines = [
        f"• *{escape_md_v2(r['name'])}* — {r.get('product_count', 0)} {suffix}"
        for r in rows
    ]
    return "\n".join(lines) if lines else t("categories_empty", lang)


def format_help(storefront_display: str, lang: str = "fa") -> str:
    if lang == "fa":
        lines = [
            f"*ربات تخفیف‌یاب* — فروشگاه فعال: *{escape_md_v2(storefront_display)}*",
            "",
            "/top — برترین تخفیف‌های امروز",
            "/outlet — حراجی‌ها و کالاهای اوت‌لت",
            "/categories — دسته‌بندی‌های کالا",
            "/search \\<عبارت\\> — جستجوی کالا یا برند",
            "/storefront — تغییر فروشگاه فعال",
            "/language — تغییر زبان ربات",
            "/subscribe — عضویت در گزارش روزانه",
            "/unsubscribe — لغو عضویت در گزارش روزانه",
        ]
    else:
        lines = [
            f"*Discount bot* — storefront: *{escape_md_v2(storefront_display)}*",
            "",
            "/top — biggest discounts today",
            "/outlet — outlet & clearance",
            "/categories — browse by category",
            "/search \\<term\\> — search by name or brand",
            "/storefront — switch storefront",
            "/language — change language",
            "/subscribe — daily digest",
            "/unsubscribe — stop the digest",
        ]
    return "\n".join(lines)


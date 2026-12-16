"""
Centralized bilingual localization module (Persian 'fa' & English 'en').
Provides fluent, natural Persian and English translations for all bot UI,
buttons, commands, messages, formatters, and admin interfaces.
"""

from typing import Any

DEFAULT_LANGUAGE = "fa"

STRINGS: dict[str, dict[str, str]] = {
    # -------------------------------------------------------------
    # Language Selection & Onboarding
    # -------------------------------------------------------------
    "lang_picker_prompt": {
        "fa": "🌐 *لطفاً زبان مورد نظر خود را انتخاب کنید:*\n\n_Please select your language:_",
        "en": "🌐 *Please select your language:*\n\n_لطفاً زبان مورد نظر خود را انتخاب کنید:_",
    },
    "btn_lang_fa": {
        "fa": "🇮🇷 فارسی",
        "en": "🇮🇷 فارسی",
    },
    "btn_lang_en": {
        "fa": "🇬🇧 English",
        "en": "🇬🇧 English",
    },
    "lang_changed": {
        "fa": "✅ زبان با موفقیت روی *فارسی* تنظیم شد\\.",
        "en": "✅ Language has been set to *English*\\.",
    },

    # -------------------------------------------------------------
    # Customer Menu Buttons
    # -------------------------------------------------------------
    "btn_top_deals": {
        "fa": "🔥 تخفیف‌های داغ",
        "en": "🔥 Top Deals",
    },
    "btn_outlet": {
        "fa": "🏷 حراج و اوت‌لت",
        "en": "🏷 Outlet",
    },
    "btn_categories": {
        "fa": "📁 دسته‌بندی‌ها",
        "en": "📁 Categories",
    },
    "btn_search": {
        "fa": "🔍 جستجوی کالا",
        "en": "🔍 Search",
    },
    "btn_storefront": {
        "fa": "🏬 انتخاب فروشگاه",
        "en": "🏬 Storefront",
    },
    "btn_refresh_deals": {
        "fa": "🔄 به‌روزرسانی تخفیف‌ها",
        "en": "🔄 Refresh Deals",
    },
    "btn_language": {
        "fa": "🌐 تغییر زبان",
        "en": "🌐 Change Language",
    },
    "btn_switch_admin": {
        "fa": "⚙️ ورود به پنل مدیریت",
        "en": "⚙️ Switch to Admin Dashboard",
    },
    "btn_back_admin": {
        "fa": "⚙️ بازگشت به پنل مدیریت",
        "en": "⚙️ Back to Admin Dashboard",
    },
    "btn_customer_view": {
        "fa": "👁 مشاهده نمای مشتریان",
        "en": "👁 Customer Deals View",
    },

    # -------------------------------------------------------------
    # Customer Welcome & Status
    # -------------------------------------------------------------
    "welcome_header": {
        "fa": "*به ربات تخفیف‌یاب خوش آمدید، {name}*",
        "en": "*Welcome, {name}*",
    },
    "storefront_label": {
        "fa": "فروشگاه فعال: *{storefront}*",
        "en": "Storefront: *{storefront}*",
    },
    "role_admin": {
        "fa": "_نقش: 👑 مدیر سیستم_",
        "en": "_Role: 👑 Administrator_",
    },
    "welcome_subtext": {
        "fa": "از گزینه‌های زیر برای مشاهده جدیدترین تخفیف‌ها و حراجی‌ها استفاده کنید\\.",
        "en": "Discover the latest discounted products and outlet deals below\\.",
    },

    # -------------------------------------------------------------
    # Navigation & Pagination Buttons
    # -------------------------------------------------------------
    "btn_prev": {
        "fa": "⬅ قبلی",
        "en": "⬅ Prev",
    },
    "btn_next": {
        "fa": "بعدی ➡",
        "en": "Next ➡",
    },
    "btn_back_categories": {
        "fa": "↩ بازگشت به دسته‌ها",
        "en": "↩ Categories",
    },
    "page_label": {
        "fa": "صفحه {page}",
        "en": "page {page}",
    },

    # -------------------------------------------------------------
    # Storefront Selection
    # -------------------------------------------------------------
    "storefront_picker_prompt": {
        "fa": "🏬 *انتخاب فروشگاه فعال*\n\nفروشگاهی که مایلید تخفیف‌های آن را مشاهده کنید انتخاب نمایید:",
        "en": "🏬 *Pick a Storefront*\n\nChoose the store you want to browse discounts for:",
    },
    "storefront_switched": {
        "fa": "✅ فروشگاه با موفقیت روی *{storefront}* تنظیم شد\\.",
        "en": "✅ Storefront set to *{storefront}*\\.",
    },
    "sf_trendyol_tr": {
        "fa": "ترندیول ترکیه (لیر)",
        "en": "Trendyol Turkey (TL)",
    },
    "sf_trendyol_uae": {
        "fa": "ترندیول امارات (درهم)",
        "en": "Trendyol UAE (AED)",
    },
    "sf_shein_tr": {
        "fa": "شین ترکیه (لیر)",
        "en": "Shein Turkey (TL)",
    },
    "sf_shein_uae": {
        "fa": "شین امارات (درهم)",
        "en": "Shein UAE (AED)",
    },
    "sf_modanisa_tr": {
        "fa": "مودانیسا ترکیه (لیر)",
        "en": "Modanisa Turkey (TL)",
    },
    "sf_modanisa_uae": {
        "fa": "مودانیسا امارات (دلار)",
        "en": "Modanisa UAE (USD)",
    },
    "sf_levelshoes_uae": {
        "fa": "لول شوز امارات (درهم)",
        "en": "Level Shoes UAE (AED)",
    },

    # -------------------------------------------------------------
    # Refresh Deals & Scraper Feedback
    # -------------------------------------------------------------
    "fetching_deals": {
        "fa": "در حال دریافت جدیدترین تخفیف‌ها از *{store_name}*، لطفاً چند لحظه صبر کنید…",
        "en": "Fetching the latest deals from *{store_name}*, this may take a few moments…",
    },
    "rate_limited_wait": {
        "fa": "⏳ لطفاً کمی صبر کنید — تخفیف‌ها {seconds} ثانیه پیش به‌روزرسانی شده‌اند\\.",
        "en": "⏳ Too quick — refreshed {seconds}s ago\\. Please wait a moment before refreshing again\\.",
    },
    "scrape_failed": {
        "fa": "❌ دریافت تخفیف‌ها با خطا مواجه شد\\. لطفاً لحظاتی بعد مجدداً تلاش کنید\\.",
        "en": "❌ Refresh failed — could not fetch live deals\\. Please try again shortly\\.",
    },
    "no_deals_found": {
        "fa": "هنوز کالای تخفیف‌داری برای این بخش ثبت نشده است\\.",
        "en": "No discounted products found yet\\.",
    },
    "no_qualifying_discounts": {
        "fa": "در حال حاضر تخفیف بالای ۳۰٪ در *{store_name}* یافت نشد\\. لطفاً بعداً بررسی فرمایید\\.",
        "en": "No products found with ≥30% discount on *{store_name}* yet\\. Check back soon\\.",
    },

    # -------------------------------------------------------------
    # Search
    # -------------------------------------------------------------
    "search_usage": {
        "fa": "برای جستجوی کالا یا برند، دستور زیر را ارسال کنید:\n`/search لباس` یا `/search zara`",
        "en": "Send `/search <term>` — e.g. `/search dress` or `/search zara`\\.",
    },
    "search_title": {
        "fa": "نتایج جستجو برای: *{term}*",
        "en": "Search results for: *{term}*",
    },
    "search_empty": {
        "fa": "متأسفانه کالای تخفیف‌داری برای عبارت _{term}_ یافت نشد\\.",
        "en": "No discounted matches for _{term}_ yet\\.",
    },

    # -------------------------------------------------------------
    # Categories
    # -------------------------------------------------------------
    "categories_title": {
        "fa": "📁 *دسته‌بندی‌های تخفیف‌دار*",
        "en": "📁 *Discounted Categories*",
    },
    "categories_empty": {
        "fa": "هنوز دسته‌بندی‌ای بارگذاری نشده است\\.",
        "en": "No categories available yet\\.",
    },
    "uncategorized_deals": {
        "fa": "سایر کالاها",
        "en": "Other products",
    },
    "category_no_products": {
        "fa": "در حال حاضر کالای تخفیف‌داری در دسته *{title}* موجود نیست\\.",
        "en": "No discounted products in *{title}* yet\\.",
    },
    "items_count_suffix": {
        "fa": "کالا",
        "en": "items",
    },

    # -------------------------------------------------------------
    # Subscriptions & Daily Digest
    # -------------------------------------------------------------
    "subscribed_success": {
        "fa": "✅ با موفقیت در گزارش روزانه تخفیف‌ها عضو شدید\\.\nارسال هر روز ساعت *{hour:02d}:{minute:02d}* (به وقت سرور)\\.",
        "en": "✅ Subscribed to the daily deals digest\\.\nDelivery every day at *{hour:02d}:{minute:02d}* (server time)\\.",
    },
    "unsubscribed_success": {
        "fa": "✅ عضویت شما در گزارش روزانه لغو شد\\.",
        "en": "✅ Unsubscribed from the daily digest\\.",
    },
    "daily_digest_header": {
        "fa": "🌅 گزارش روزانه تخفیف‌ها · {storefront}",
        "en": "🌅 Daily deals digest · {storefront}",
    },

    # -------------------------------------------------------------
    # Formatters & Links
    # -------------------------------------------------------------
    "link_view_site": {
        "fa": "مشاهده در سایت",
        "en": "View on Site",
    },
    "link_buy_on_store": {
        "fa": "خرید از {store}",
        "en": "Buy on {store}",
    },
    "outlet_badge": {
        "fa": "🏷 *\\-{pct}% حراج اوت‌لت*",
        "en": "🏷 *\\-{pct}% Outlet*",
    },
    "deal_badge": {
        "fa": "🔥 *\\-{pct}%*",
        "en": "🔥 *\\-{pct}%*",
    },
    "top_deals_header": {
        "fa": "برترین تخفیف‌ها · {storefront}",
        "en": "Top deals · {storefront}",
    },
    "outlet_deals_header": {
        "fa": "حراجی‌ها و کالاهای اوت‌لت ({storefront})",
        "en": "Outlet & Clearance deals ({storefront})",
    },

    # -------------------------------------------------------------
    # Admin Interface & Actions
    # -------------------------------------------------------------
    "admin_dashboard_title": {
        "fa": (
            "👑 *داشبورد مدیریت ربات*\n\n"
            "🏬 فروشگاه‌های فعال: *{enabled}/{total}*\n"
            "📢 وضعیت انتشار در کانال: *{mode}*\n\n"
            "یک عملیات مدیریتی را انتخاب نمایید:"
        ),
        "en": (
            "👑 *Administrator Dashboard*\n\n"
            "🏬 Dynamic Stores: *{enabled}/{total}* active\n"
            "📢 Channel Publishing: *{mode}*\n\n"
            "Choose an administrative management action below:"
        ),
    },
    "btn_admin_stores": {
        "fa": "🏬 مدیریت فروشگاه‌ها",
        "en": "🏬 Manage Stores",
    },
    "btn_admin_add_guide": {
        "fa": "➕ راهنمای افزودن",
        "en": "➕ Add Store Guide",
    },
    "btn_admin_scrape_all": {
        "fa": "⚡ تازه‌سازی همه",
        "en": "⚡ Refresh all",
    },
    "btn_admin_reload": {
        "fa": "🔄 بارگذاری مجدد",
        "en": "🔄 Reload stores",
    },
    "btn_admin_publishing": {
        "fa": "📢 انتشار کانال",
        "en": "📢 Publishing",
    },
    "btn_admin_templates": {
        "fa": "📋 قالب‌های JSON",
        "en": "📋 JSON templates",
    },
    "btn_admin_back_stores": {
        "fa": "↩ بازگشت به فروشگاه‌ها",
        "en": "↩ Back to Stores",
    },
    "btn_admin_back_menu": {
        "fa": "↩ منوی مدیریت",
        "en": "↩ Admin Menu",
    },
    "btn_store_enable": {
        "fa": "🟢 فعال‌سازی فروشگاه",
        "en": "🟢 Enable Store",
    },
    "btn_store_disable": {
        "fa": "🔴 غیرفعال‌سازی فروشگاه",
        "en": "🔴 Disable Store",
    },
    "btn_store_delete": {
        "fa": "🗑 حذف فروشگاه",
        "en": "🗑 Delete Store",
    },

    # Admin Login & Status
    "admin_only_error": {
        "fa": "⛔ *این بخش مخصوص مدیران است\\.*\nبرای احراز هویت از دستور `/admin_login <رمز_عبور>` استفاده نمایید\\.",
        "en": "⛔ *Admin only\\.*\nIf you have the admin password, use `/admin_login <password>` to authenticate\\.",
    },
    "admin_login_usage": {
        "fa": "نحوه استفاده: `/admin_login <رمز_عبور>`",
        "en": "Usage: `/admin_login <password>`",
    },
    "admin_login_success": {
        "fa": "👑 *حالت مدیریت با موفقیت فعال شد\\!*",
        "en": "👑 *Admin Mode Activated\\!*",
    },
    "admin_login_invalid": {
        "fa": "❌ رمز عبور مدیریت اشتباه است\\.",
        "en": "❌ Incorrect admin password\\.",
    },
    "admin_logged_out": {
        "fa": "🔒 *از حالت مدیریت خارج شدید\\.*\n\nاکنون در نمای معمولی کاربری قرار دارید\\.",
        "en": "🔒 *Logged out of Admin Mode\\.*\n\nYou are now in regular customer view\\.",
    },

    # Admin Channel Publishing
    "pub_auto_header": {
        "fa": "🔁 *خودکار* — هر {interval} دقیقه",
        "en": "🔁 *Automatic* — every {interval} min",
    },
    "pub_manual_header": {
        "fa": "🖐 *دستی*",
        "en": "🖐 *Manual*",
    },
    "btn_pub_switch_manual": {
        "fa": "⏸ تغییر به حالت دستی",
        "en": "⏸ Switch to Manual",
    },
    "btn_pub_switch_auto": {
        "fa": "▶ تغییر به حالت خودکار",
        "en": "▶ Switch to Automatic",
    },
    "btn_pub_now": {
        "fa": "📤 انتشار فوری در کانال",
        "en": "📤 Publish now",
    },
    "pub_menu_body": {
        "fa": (
            "وضعیت انتشار: {header}\n\n"
            "*دستی* — ارسال‌های خودکار جدید متوقف‌اند؛ می‌توانید از *انتشار فوری* استفاده کنید\\.\n"
            "*خودکار* — ربات هر {interval} دقیقه فروشگاه‌ها را بررسی و تخفیف‌های ویژه جدید را در کانال ارسال می‌کند\\.\n\n"
            "می‌توانید در هر دو حالت برای ارسال فوری روی *انتشار فوری* بزنید\\."
        ),
        "en": (
            "Publishing mode: {header}\n\n"
            "*Manual* — new automatic runs are paused\\. Use *Publish now* for manual delivery\\.\n"
            "*Automatic* — every {interval} minutes the bot refreshes every storefront and posts the latest qualifying deals to the channel\\.\n\n"
            "Tap *Publish now* to drain the queue immediately in either mode\\."
        ),
    },
    "pub_in_progress": {
        "fa": "⏳ ارسال تخفیف‌ها به کانال در حال حاضر در حال انجام است\\.",
        "en": "⏳ Channel broadcast is already in progress\\. Please wait a moment\\.",
    },
    "pub_no_candidates": {
        "fa": "ℹ️ تخفیف جدیدی برای ارسال وجود ندارد\\. تمام تخفیف‌های بالای {pct}٪ قبلاً در کانال ارسال شده‌اند\\.",
        "en": "ℹ️ No new deals pending to publish\\. All deals with ≥{pct}% discount have already been posted\\.",
    },
    "pub_starting": {
        "fa": "📤 در حال ارسال {count} کالای تخفیف‌دار ویژه (بالای {pct}٪) به کانال…",
        "en": "📤 Publishing {count} qualifying deal(s) (≥{pct}%) to the channel…",
    },
    "pub_finished": {
        "fa": "✅ پایان انتشار\\! تعداد {count} کالا در کانال تلگرام ارسال شد\\.",
        "en": "✅ Finished\\! Posted {count} product(s) to the channel\\.",
    },
    "pub_failed": {
        "fa": "❌ ارسال به کانال با خطا مواجه شد — لطفاً لاگ سرور را بررسی کنید\\.",
        "en": "❌ Publish failed — please check server logs\\.",
    },

    # Admin Scrape All
    "scrape_all_starting": {
        "fa": "🚀 فرآیند دریافت تخفیف برای تمام فروشگاه‌ها در پس‌زمینه آغاز شد…",
        "en": "🚀 Starting scrape across all storefronts in background…",
    },
    "scrape_all_done": {
        "fa": "✅ دریافت تخفیف‌های تمام فروشگاه‌ها با موفقیت پایان یافت\\!",
        "en": "✅ Background scrape of all storefronts completed\\!",
    },
    "registry_reloaded": {
        "fa": "🔄 رجیستری فروشگاه‌ها با موفقیت به‌روزرسانی شد\\.",
        "en": "🔄 Scraper registry reloaded successfully\\.",
    },

    # Customer View Preview
    "customer_view_preview_text": {
        "fa": "👁 *پیش‌نمایش منوی تخفیف‌های مشتریان*\nفروشگاه: *{storefront}*",
        "en": "👁 *Customer Deals View Preview*\nStorefront: *{storefront}*",
    },

    # Dynamic Stores Management
    "dynamic_stores_empty": {
        "fa": "🏬 *فروشگاه‌های پویا*\n\nهنوز فروشگاه پویایی ثبت نشده است\\.\nبرای افزودن از دستور `/addstore <JSON>` یا راهنمای افزودن استفاده نمایید\\.",
        "en": "🏬 *Dynamic Stores*\n\nNo dynamic stores registered yet\\.\nUse `/addstore <JSON>` or check `/sample_store` to add one\\.",
    },
    "dynamic_stores_list_title": {
        "fa": "🏬 *لیست فروشگاه‌های پویا*\n\nبرای مشاهده تنظیمات یا تغییر وضعیت فعال/غیرفعال، فروشگاه مورد نظر را انتخاب کنید:",
        "en": "🏬 *Dynamic Stores List*\n\nSelect a store below to view settings or toggle state:",
    },
    "addstore_usage": {
        "fa": "نحوه استفاده: `/addstore <JSON>`\n\nتنظیمات کامل فروشگاه را با فرمت JSON ارسال کنید\\.\nبرای مشاهده قالب‌ها از دستور `/sample_store` استفاده فرمایید\\.",
        "en": "Usage: `/addstore <JSON>`\n\nSend the complete JSON configuration object for the dynamic store\\.\nUse `/sample_store` to view templates\\.",
    },
    "store_saved_success": {
        "fa": "✅ فروشگاه *{code}* ذخیره شد\\!",
        "en": "✅ Store *{code}* saved\\!",
    },
    "delstore_usage": {
        "fa": "نحوه استفاده: `/delstore <کد_فروشگاه>`",
        "en": "Usage: `/delstore <store_code>`",
    },
    "store_not_found": {
        "fa": "فروشگاه '{code}' یافت نشد\\.",
        "en": "Store '{code}' not found\\.",
    },
    "store_deleted_success": {
        "fa": "🗑 فروشگاه *{code}* با موفقیت حذف شد\\.",
        "en": "🗑 Store *{code}* deleted from dynamic stores\\.",
    },

    # Plain-text copy for interactive states. Escape it when rendering MarkdownV2.
    "admin_callback_denied": {
        "fa": "این دکمه فقط برای مدیران فعال است.",
        "en": "This button is available to admins only.",
    },
    "stale_message": {
        "fa": "این پیام دیگر در دسترس نیست. برای ادامه /start را بزنید.",
        "en": "This message is unavailable. Use /start to continue.",
    },
    "admin_managed_access": {
        "fa": "دسترسی مدیریت شما در تنظیمات ربات تعریف شده است.",
        "en": "Your admin access is managed in the bot configuration.",
    },
    "stale_button": {
        "fa": "این دکمه دیگر فعال نیست. از منوی اصلی ادامه دهید.",
        "en": "This button is no longer active. Continue from Home.",
    },
    "btn_home": {
        "fa": "🏠 منوی اصلی",
        "en": "🏠 Home",
    },
    "btn_settings": {
        "fa": "⚙️ تنظیمات",
        "en": "⚙️ Settings",
    },
    "btn_digest": {
        "fa": "🔔 گزارش روزانه",
        "en": "🔔 Daily digest",
    },
    "btn_cancel": {
        "fa": "انصراف",
        "en": "Cancel",
    },
    "btn_search_again": {
        "fa": "🔍 جستجوی دوباره",
        "en": "🔍 Search again",
    },
    "btn_retry": {
        "fa": "🔄 تلاش دوباره",
        "en": "🔄 Try again",
    },
    "btn_digest_on": {
        "fa": "فعال‌کردن گزارش",
        "en": "Turn on digest",
    },
    "btn_digest_off": {
        "fa": "غیرفعال‌کردن گزارش",
        "en": "Turn off digest",
    },
    "settings_title": {
        "fa": "تنظیمات",
        "en": "Settings",
    },
    "search_prompt": {
        "fa": "نام کالا یا برند را در پیام بعدی بفرستید. مثال: کفش یا Zara",
        "en": "Send a product or brand name. For example, shoes or Zara.",
    },
    "search_group_hint": {
        "fa": "در پاسخ به همین پیام، نام کالا یا برند را بفرستید.",
        "en": "Reply to this message with a product or brand name.",
    },
    "search_expired": {
        "fa": "زمان جستجو تمام شد. برای ادامه، دوباره جستجو را بزنید.",
        "en": "This search expired. Tap Search again to continue.",
    },
    "search_too_long": {
        "fa": "برای جستجو، نام کوتاه‌تری بفرستید (حداکثر ۱۲۰ نویسه).",
        "en": "Use a shorter search term (up to 120 characters).",
    },
    "search_query_heading": {
        "fa": "نتایج جستجو برای «{term}»",
        "en": "Search results for “{term}”",
    },
    "search_no_match": {
        "fa": "کالایی برای «{term}» پیدا نشد. نام کوتاه‌تری امتحان کنید یا فروشگاه را تغییر دهید.",
        "en": "No deals matched “{term}”. Try a shorter name or switch stores.",
    },
    "category_position": {
        "fa": "صفحه {page} از {total}",
        "en": "Page {page} of {total}",
    },
    "category_scope": {
        "fa": "دستهٔ انتخاب‌شده: {category}",
        "en": "Selected category: {category}",
    },
    "btn_set_category": {
        "fa": "ذخیرهٔ این دسته برای من",
        "en": "Save this category for me",
    },
    "btn_clear_category": {
        "fa": "نمایش همهٔ دسته‌ها",
        "en": "Show all categories",
    },
    "category_stale": {
        "fa": "این دسته برای فروشگاه فعلی در دسترس نیست. یک دسته دیگر را انتخاب کنید.",
        "en": "This category is unavailable for your current store. Choose another category.",
    },
    "storefront_unavailable": {
        "fa": "این فروشگاه دیگر در دسترس نیست. فروشگاه دیگری را انتخاب کنید.",
        "en": "This storefront is unavailable. Choose another store.",
    },
    "refresh_queued": {
        "fa": "در صف به‌روزرسانی {store_name}…",
        "en": "Waiting to refresh {store_name}…",
    },
    "refresh_active": {
        "fa": "در حال به‌روزرسانی تخفیف‌های {store_name}…",
        "en": "Refreshing deals from {store_name}…",
    },
    "refresh_daily_sample": {
        "fa": "گزیدهٔ امروز {store_name} · روزی یک بار به‌روزرسانی می‌شود.",
        "en": "Today's selection from {store_name} · updated once a day.",
    },
    "refresh_cached": {
        "fa": "تخفیف‌های ذخیره‌شده برای {store_name} · به‌روزرسانی {seconds} ثانیه پیش",
        "en": "Saved deals for {store_name} · refreshed {seconds}s ago",
    },
    "refresh_fresh": {
        "fa": "به‌روزرسانی {store_name} پایان یافت.",
        "en": "Refresh finished for {store_name}.",
    },
    "archived_price": {
        "fa": "قیمت قدیمی · ثبت در {date}",
        "en": "Older price · recorded on {date}",
    },
    "last_product_seen": {
        "fa": "تازه‌ترین زمان ثبت بین این کالاها · {date} UTC",
        "en": "Newest record shown · {date} UTC",
    },
    "refresh_saved": {
        "fa": "به‌روزرسانی {store_name} انجام نشد. تخفیف‌های ذخیره‌شده را می‌بینید.",
        "en": "Couldn’t refresh {store_name}. Showing saved deals.",
    },
    "refresh_failed_empty": {
        "fa": "به‌روزرسانی {store_name} انجام نشد و تخفیف ذخیره‌شده‌ای در دسترس نیست.",
        "en": "Couldn’t refresh {store_name}, and there are no saved deals to show.",
    },
    "sales_suspended": {
        "fa": "فروش شین در ترکیه موقتاً متوقف است. می‌توانید شین امارات را انتخاب کنید.",
        "en": "SHEIN has temporarily suspended sales in Turkey. You can select SHEIN UAE.",
    },
    "refresh_source_blocked": {
        "fa": "سایت {store_name} فعلاً دسترسی بات به قیمت‌ها را محدود کرده است. می‌توانید یک فروشگاه دیگر انتخاب کنید.",
        "en": "{store_name} is currently limiting access to its prices. You can choose another store.",
    },
    "refresh_no_deals": {
        "fa": "برای این فروشگاه تخفیفی پیدا نشد. فروشگاه دیگری را امتحان کنید.",
        "en": "No deals found for this store. Try another storefront.",
    },
    "digest_schedule": {
        "fa": "ارسال روزانه ساعت {time} ({zone}) برای فروشگاه فعال شما.",
        "en": "Sent daily at {time} ({zone}) for your active storefront.",
    },
    "digest_on": {
        "fa": "گزارش روزانه روشن است.",
        "en": "Daily digest is on.",
    },
    "digest_off": {
        "fa": "گزارش روزانه خاموش است.",
        "en": "Daily digest is off.",
    },
    "admin_mode_auto": {
        "fa": "خودکار",
        "en": "Automatic",
    },
    "admin_mode_manual": {
        "fa": "دستی",
        "en": "Manual",
    },
    "admin_store_enabled": {
        "fa": "🟢 فعال",
        "en": "🟢 Enabled",
    },
    "admin_store_disabled": {
        "fa": "🔴 غیرفعال",
        "en": "🔴 Disabled",
    },
    "admin_store_summary": {
        "fa": "وضعیت: {status}\nشناسه: {code}\nنوع اتصال: {flow}\nشناسه ویترین: {storefront}\nارز: {currency}\nنشانی: {url}",
        "en": "Status: {status}\nCode: {code}\nConnection: {flow}\nStorefront code: {storefront}\nCurrency: {currency}\nURL: {url}",
    },
    "store_delete_prompt": {
        "fa": "فروشگاه «{name}» ({code}) حذف شود؟ پس از حذف، ربات دیگر این فروشگاه را به‌روزرسانی نمی‌کند.",
        "en": "Delete “{name}” ({code})? The bot will stop refreshing this storefront.",
    },
    "btn_confirm_delete": {
        "fa": "بله، حذف شود",
        "en": "Yes, delete store",
    },
    "store_delete_expired": {
        "fa": "تأیید حذف منقضی شده یا تنظیمات فروشگاه تغییر کرده است. برای حذف، دوباره اقدام کنید.",
        "en": "The confirmation expired or the store changed. Start deletion again if needed.",
    },
    "store_invalid_details": {
        "fa": "نام فروشگاه، ارز و نشانی معتبر با http یا https وارد کنید.",
        "en": "Provide a display name, currency code, and valid http or https base URL.",
    },
    "store_invalid_id": {
        "fa": "شناسه فروشگاه و ویترین باید کوتاه و شامل حروف انگلیسی، عدد، خط تیره یا زیرخط باشند.",
        "en": "Use short store and storefront codes with letters, numbers, hyphens, or underscores.",
    },
    "store_conflicting_id": {
        "fa": "این شناسه برای فروشگاه یا ویترین دیگری استفاده می‌شود. شناسه دیگری انتخاب کنید.",
        "en": "This code belongs to another store or storefront. Choose a different code.",
    },
    "store_invalid_payload": {
        "fa": "تنظیمات باید یک شیء JSON باشند. از یکی از قالب‌ها شروع کنید.",
        "en": "Send one JSON object. Start from a config template.",
    },
    "store_invalid_json": {
        "fa": "JSON در سطر {line}، ستون {column} معتبر نیست. متن را اصلاح و دوباره ارسال کنید.",
        "en": "Invalid JSON at line {line}, column {column}. Correct the input and resend it.",
    },
    "store_missing_fields": {
        "fa": "این فیلدهای الزامی را اضافه کنید: {fields}",
        "en": "Add these required fields: {fields}",
    },
    "store_invalid_flow": {
        "fa": "مقدار flow_type باید api یا header باشد.",
        "en": "Set flow_type to api or header.",
    },
    "store_invalid_config": {
        "fa": "در config، یک نشانی list_url و یک شیء fields با فیلدهای نام، شناسه و نشانی کالا وارد کنید.",
        "en": "In config, enter a list_url and a fields object with name, product_id, and url mappings.",
    },
    "store_add_guide": {
        "fa": "افزودن یا ویرایش فروشگاه پویا\n\nقالب متناسب را باز کنید و مقادیر نمونه را جایگزین کنید. سپس آن را بعد از /addstore بفرستید. ارسال با همان شناسه، فروشگاه موجود را ویرایش می‌کند.",
        "en": "Add or edit a dynamic store\n\nOpen a config template and replace the example values. Send it after /addstore. Reusing an existing code updates that store.",
    },
    "store_templates_intro": {
        "fa": "قالب دلخواه را کپی و مقادیر آن را جایگزین کنید. سپس آن را بعد از /addstore بفرستید.",
        "en": "Copy a template and replace its example values. Send it after /addstore.",
    },
    "scrape_all_busy": {
        "fa": "به‌روزرسانی همه فروشگاه‌ها در حال انجام است.",
        "en": "An all-store refresh is already running.",
    },
    "scrape_all_progress": {
        "fa": "در حال به‌روزرسانی {count} ویترین…",
        "en": "Refreshing {count} storefronts…",
    },
    "scrape_all_result": {
        "fa": "به‌روزرسانی پایان یافت. موفق: {ok} · ناموفق: {failed}",
        "en": "Refresh finished. Succeeded: {ok} · Failed: {failed}",
    },
    "pub_no_channel": {
        "fa": "کانال انتشار تنظیم نشده است.",
        "en": "No publishing channel is configured.",
    },
    "pub_none_pending": {
        "fa": "تخفیف جدیدی با حداقل {pct}٪ برای ارسال وجود ندارد.",
        "en": "No new deals meet the {pct}% publishing threshold.",
    },
    "pub_result": {
        "fa": "ارسال شد: {posted} · در صف: {pending}",
        "en": "Posted: {posted} · Still pending: {pending}",
    },
    "pub_outcome_failed": {
        "fa": "ارسال به کانال انجام نشد. دسترسی ربات به کانال را بررسی کنید و دوباره تلاش کنید.",
        "en": "Couldn’t post to the channel. Check the bot’s channel access and try again.",
    },
    "admin_login_disabled": {
        "fa": "ورود با رمز غیرفعال است. از مدیر ربات بخواهید دسترسی شما را تنظیم کند.",
        "en": "Password login is disabled. Ask the bot owner to configure your access.",
    },
    "link_open_store": {
        "fa": "مشاهده در {store}",
        "en": "View at {store}",
    },
    "store_invalid_enabled": {
        "fa": "برای enabled مقدار true یا false وارد کنید.",
        "en": "Set enabled to true or false.",
    },
    "store_invalid_mapping": {
        "fa": "مسیرهای JSON و تنظیمات را بررسی کنید. قالب نمونه را باز کنید و دوباره تلاش کنید.",
        "en": "Check the JSON paths and settings. Open a template and try again.",
    },
    "unknown_product": {
        "fa": "کالای بی‌نام",
        "en": "Unnamed product",
    },
    "cart_price": {
        "fa": "قیمت در سبد خرید",
        "en": "Price in cart",
    },
    "pair_purchase": {
        "fa": "خرید دونفره",
        "en": "Two-person group",
    },
    "solo_purchase": {
        "fa": "خرید تکی",
        "en": "Solo",
    },
    "purchase_login": {
        "fa": "برای مشاهدهٔ جزئیات وارد حساب فروشگاه شوید",
        "en": "Sign in at the store for details",
    },
    "price_unavailable": {
        "fa": "قیمت در دسترس نیست",
        "en": "Price unavailable",
    },
    "sf_amazon_ae": {
        "fa": "آمازون امارات (درهم AED)",
        "en": "Amazon UAE (AED)",
    },
    "sf_amazon_sa": {
        "fa": "آمازون عربستان (ریال SAR)",
        "en": "Amazon Saudi Arabia (SAR)",
    },
    "sf_nike_uae": {
        "fa": "نایکی امارات (درهم AED)",
        "en": "Nike UAE (AED)",
    },
    "sf_decathlon_uae": {
        "fa": "دکاتلون امارات (درهم AED)",
        "en": "Decathlon UAE (AED)",
    },
    "sf_virgin_uae": {
        "fa": "ویرجین مگاستور امارات (درهم AED)",
        "en": "Virgin Megastore UAE (AED)",
    },
    "sf_puma_uae": {
        "fa": "پوما امارات (درهم AED)",
        "en": "PUMA UAE (AED)",
    },
    "sf_mumzworld_uae": {
        "fa": "مامزورلد امارات (درهم AED)",
        "en": "Mumzworld UAE (AED)",
    },
    "sf_elctoys_uae": {
        "fa": "فروشگاه اسباب‌بازی ELC امارات (درهم AED)",
        "en": "ELC Toys UAE (AED)",
    },
    "sf_clearance_uae": {
        "fa": "کلیرنس امارات (درهم AED)",
        "en": "Clearance.ae UAE (AED)",
    },
    "sf_faces_uae": {
        "fa": "فیسز امارات (درهم AED)",
        "en": "Faces UAE (AED)",
    },
    "sf_squatwolf_uae": {
        "fa": "اسکوات‌ولف امارات (درهم AED)",
        "en": "SQUATWOLF UAE (AED)",
    },
    "sf_underarmour_uae": {
        "fa": "آندر آرمور امارات (درهم AED)",
        "en": "Under Armour UAE (AED)",
    },
    "sf_underarmour_sa": {
        "fa": "آندر آرمور عربستان (ریال SAR)",
        "en": "Under Armour Saudi Arabia (SAR)",
    },
    "sf_jashanmal_uae": {
        "fa": "جشن‌مال امارات (درهم AED)",
        "en": "Jashanmal UAE (AED)",
    },
    "sf_toycorner_uae": {
        "fa": "توی کورنر امارات (درهم AED)",
        "en": "Toy Corner UAE (AED)",
    },
    "sf_amazon_tr": {
        "fa": "آمازون ترکیه (لیر TRY)",
        "en": "Amazon Turkey (TRY)",
    },
    "sf_cider_global": {
        "fa": "سایدر جهانی (دلار USD)",
        "en": "Cider Global (USD)",
    },
    "sf_ounass_uae": {
        "fa": "اوناس امارات (درهم AED)",
        "en": "Ounass UAE (AED)",
    },
    "sf_banggood_global": {
        "fa": "بنگ‌گود جهانی (دلار USD)",
        "en": "Banggood Global (USD)",
    },
    "sf_notino_it": {"fa": "نوتینو ایتالیا (یورو EUR)", "en": "Notino Italy (EUR)"},
    "recommended_price": {"fa": "قیمت پیشنهادی", "en": "Recommended price"},
    "highest_price": {"fa": "بالاترین قیمت ثبت‌شده", "en": "Historical high"},
    "sf_lcwaikiki_tr": {
        "fa": "ال‌سی وایکیکی ترکیه (لیر TRY)",
        "en": "LC Waikiki Turkey (TRY)",
    },
}


def t(key: str, lang: str = "fa", **kwargs: Any) -> str:
    """
    Retrieve localized string by key and language with formatted parameters.
    Falls back to English if the key is not translated for the given language.
    """
    selected_lang = lang if lang in ("fa", "en") else DEFAULT_LANGUAGE
    entry = STRINGS.get(key)
    if not entry:
        return key

    template = entry.get(selected_lang) or entry.get("en") or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template

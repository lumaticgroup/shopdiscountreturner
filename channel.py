"""
≥N% off Telegram channel firehose. Called after every scrape completes;
posts any qualifying product that hasn't been posted yet (or is now at a
deeper discount than when we last posted it).

De-dup lives in the `channel_posts` DB table; the poster is idempotent.
"""

import asyncio
import logging

from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden

import config
import db
from formatters import format_channel_caption
from scraper.stores import store_for_storefront

logger = logging.getLogger("channel")


def _is_permanent_channel_error(err: Exception) -> bool:
    """
    Errors that mean "no product will ever post to this channel" — bail out
    of the whole batch instead of looping and hitting the API N times for
    the same guaranteed rejection.

    Forbidden: the bot isn't a member/admin of the channel, or was kicked.
    BadRequest with "chat not found": TELEGRAM_CHANNEL_ID typo'd.
    """
    if isinstance(err, Forbidden):
        return True
    if isinstance(err, BadRequest):
        msg = str(err).lower()
        return "chat not found" in msg or "chat_id is empty" in msg
    return False


async def post_qualifying_deals(bot: Bot) -> int:
    """
    Post every qualifying product to the configured channel. Returns the
    number of successful posts. No-op if TELEGRAM_CHANNEL_ID is unset.
    """
    if not config.TELEGRAM_CHANNEL_ID:
        logger.info("TELEGRAM_CHANNEL_ID not set — skipping channel firehose")
        return 0

    candidates = db.list_channel_candidates(config.CHANNEL_MIN_DISCOUNT_PCT)
    if not candidates:
        logger.info("No qualifying candidates for channel")
        return 0

    delay = 60.0 / max(1, config.CHANNEL_POST_RATE_PER_MIN)
    posted = 0
    for row in candidates:
        try:
            store = store_for_storefront(row["storefront"])
            store_name = store.display_name
        except ValueError:
            store_name = row["storefront"]

        caption = format_channel_caption(row, store_name)
        image = row.get("image_url")
        message_id = None
        try:
            if image:
                msg = await bot.send_photo(
                    chat_id=config.TELEGRAM_CHANNEL_ID,
                    photo=image,
                    caption=caption,
                    parse_mode=ParseMode.MARKDOWN_V2,
                )
            else:
                msg = await bot.send_message(
                    chat_id=config.TELEGRAM_CHANNEL_ID,
                    text=caption,
                    parse_mode=ParseMode.MARKDOWN_V2,
                    disable_web_page_preview=False,
                )
            message_id = msg.message_id
        except Exception as e:
            # Some errors are per-product (bad image URL, MarkdownV2 escape
            # issue in the caption) — we can retry with plain text. Others
            # (Forbidden: not a member, BadRequest: chat not found) apply to
            # EVERY candidate and there's no point iterating N times just to
            # rack up N identical 403s. Abort the whole run in that case.
            if _is_permanent_channel_error(e):
                logger.error(
                    "Channel firehose aborted after 1 attempt: %s. "
                    "Check that the bot is an ADMIN of %s with post-message "
                    "permission, and that TELEGRAM_CHANNEL_ID is correct.",
                    e, config.TELEGRAM_CHANNEL_ID,
                )
                return posted
            logger.warning(
                "send_photo failed for %s/%s (%s) — falling back to text",
                row["storefront"], row["product_id"], e,
            )
            try:
                msg = await bot.send_message(
                    chat_id=config.TELEGRAM_CHANNEL_ID,
                    text=caption,
                    parse_mode=ParseMode.MARKDOWN_V2,
                    disable_web_page_preview=False,
                )
                message_id = msg.message_id
            except Exception as e2:
                if _is_permanent_channel_error(e2):
                    logger.error(
                        "Channel firehose aborted after 1 attempt: %s. "
                        "Check that the bot is an ADMIN of %s with post-message "
                        "permission, and that TELEGRAM_CHANNEL_ID is correct.",
                        e2, config.TELEGRAM_CHANNEL_ID,
                    )
                    return posted
                logger.exception(
                    "Channel post failed for %s/%s",
                    row["storefront"], row["product_id"],
                )
                await asyncio.sleep(delay)
                continue

        db.record_channel_post(
            storefront=row["storefront"],
            product_id=row["product_id"],
            discount_pct=int(row["discount_pct"] or 0),
            price=row.get("price"),
            message_id=message_id,
        )
        posted += 1
        await asyncio.sleep(delay)

    logger.info("Channel firehose: posted %d/%d candidates",
                posted, len(candidates))
    return posted


def _channel_target(channel_id):
    """Telegram accepts int ids; usernames stay strings."""
    if isinstance(channel_id, str) and channel_id.lstrip("-").isdigit():
        return int(channel_id)
    return channel_id


async def post_user_channel_deals(
    bot: Bot,
    chat_id: int,
    channel_id: str,
    candidates: list,
    lang: str = "fa",
) -> int:
    """
    Post this user's qualifying deals to their own channel.
    De-dup is per chat_id via user_channel_posts. Returns posts sent.
    A permanent channel error aborts the rest of this user's batch.
    """
    if not channel_id or not candidates:
        return 0

    target = _channel_target(channel_id)
    delay = 60.0 / max(1, config.CHANNEL_POST_RATE_PER_MIN)
    posted = 0
    for row in candidates:
        try:
            store = store_for_storefront(row["storefront"])
            store_name = store.display_name
        except ValueError:
            store_name = row["storefront"]

        caption = format_channel_caption(row, store_name, lang=lang)
        image = row.get("image_url")
        message_id = None
        try:
            if image:
                msg = await bot.send_photo(
                    chat_id=target,
                    photo=image,
                    caption=caption,
                    parse_mode=ParseMode.MARKDOWN_V2,
                )
            else:
                msg = await bot.send_message(
                    chat_id=target,
                    text=caption,
                    parse_mode=ParseMode.MARKDOWN_V2,
                    disable_web_page_preview=False,
                )
            message_id = msg.message_id
        except Exception as e:
            if _is_permanent_channel_error(e):
                logger.error(
                    "User channel post aborted for chat %s channel %s: %s",
                    chat_id, channel_id, e,
                )
                return posted
            logger.warning(
                "send_photo failed for %s/%s (%s) — falling back to text",
                row["storefront"], row["product_id"], e,
            )
            try:
                msg = await bot.send_message(
                    chat_id=target,
                    text=caption,
                    parse_mode=ParseMode.MARKDOWN_V2,
                    disable_web_page_preview=False,
                )
                message_id = msg.message_id
            except Exception as e2:
                if _is_permanent_channel_error(e2):
                    logger.error(
                        "User channel post aborted for chat %s channel %s: %s",
                        chat_id, channel_id, e2,
                    )
                    return posted
                logger.exception(
                    "Channel post failed for %s/%s",
                    row["storefront"], row["product_id"],
                )
                await asyncio.sleep(delay)
                continue

        db.record_user_channel_post(
            chat_id=chat_id,
            storefront=row["storefront"],
            product_id=row["product_id"],
            discount_pct=int(row["discount_pct"] or 0),
            price=row.get("price"),
            message_id=message_id,
        )
        posted += 1
        await asyncio.sleep(delay)

    logger.info(
        "User channel %s: posted %d/%d candidates",
        channel_id, posted, len(candidates),
    )
    return posted

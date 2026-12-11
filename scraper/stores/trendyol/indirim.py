"""Compatibility exports for Trendyol's secondary price source."""

from .._http.indirim import SOURCE, VALID_FOR, parse_editor_offers, scrape_editor_offers

__all__ = ["SOURCE", "VALID_FOR", "parse_editor_offers", "scrape_editor_offers"]

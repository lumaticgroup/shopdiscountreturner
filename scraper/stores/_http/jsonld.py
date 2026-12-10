"""Read typed JSON-LD objects published in storefront HTML."""

import json
from collections.abc import Iterator

from bs4 import BeautifulSoup


def structured_objects(soup: BeautifulSoup, kind: str) -> Iterator[dict]:
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.get_text())
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == kind:
            yield data

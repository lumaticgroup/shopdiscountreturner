"""Read JSON text chunks already published in a Next.js HTML response."""

import json


_CHUNK_PREFIX = "self.__next_f.push("


def flight_text(soup):
    chunks = []
    for script in soup.find_all("script"):
        text = script.get_text().strip().removesuffix(";")
        if not text.startswith(_CHUNK_PREFIX + "[1,") or not text.endswith(")"):
            continue
        try:
            chunk = json.loads(text[len(_CHUNK_PREFIX):-1])[1]
        except ValueError:
            continue
        if isinstance(chunk, str):
            chunks.append(chunk)
    return "".join(chunks)

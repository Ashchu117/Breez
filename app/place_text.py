"""Shared normalization for the Florida index and query parser."""

import re
from unicodedata import normalize


def place_words(text):
    text = normalize("NFKD", text.casefold()).replace("&", " and ")
    text = re.sub(r"['’]", "", text)
    text = "".join(ch for ch in text if not 0x300 <= ord(ch) <= 0x36F)
    return " ".join(re.findall(r"[^\W_]+", text))

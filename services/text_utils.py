from __future__ import annotations

import re


URL_PATTERN = re.compile(r"https?://[^\s>]+")


def normalize_text(text: str) -> str:
    return " ".join(text.lower().split())


def extract_urls(text: str) -> list[str]:
    return list(dict.fromkeys(match.group(0).rstrip(").,") for match in URL_PATTERN.finditer(text)))

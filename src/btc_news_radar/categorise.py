"""Rule-based topic hints. Heuristic keyword matching only: not analysis, not signals."""
from __future__ import annotations

import re

from btc_news_radar.config import CATEGORIES


class Categoriser:
    def __init__(self, rules: dict[str, list[str]]):
        self._compiled: list[tuple[str, str, re.Pattern]] = []
        for cat in CATEGORIES:
            for phrase in rules.get(cat, []):
                pat = re.compile(r"(?<![\w])" + re.escape(phrase.strip()) + r"(?![\w])", re.IGNORECASE)
                self._compiled.append((cat, phrase.strip(), pat))

    def categorise(self, title: str | None, summary: str | None) -> tuple[list[str], list[str]]:
        text = f"{title or ''} \n {summary or ''}"
        cats: list[str] = []
        kws: list[str] = []
        for cat, phrase, pat in self._compiled:
            if pat.search(text):
                if cat not in cats:
                    cats.append(cat)
                if phrase.lower() not in (k.lower() for k in kws):
                    kws.append(phrase)
        if not cats:
            cats = ["GENERAL_UNCLASSIFIED"]
        return cats, kws

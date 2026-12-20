"""Rule-based topic hints. Heuristic keyword matching only: not analysis, not signals."""
from __future__ import annotations

import re

from btc_news_radar.config import CATEGORIES


_MAY_MONTH_GUARD = (
    r"(?<!\bin\s)(?<!\bof\s)(?<!\bfor\s)(?<!\bsince\s)(?<!\buntil\s)"
    r"(?<!\bfrom\s)(?<!\bby\s)(?<!\bduring\s)(?<![\w])may(?![\w])(?!\s+\d)"
)


def _compile_phrase(phrase: str) -> re.Pattern:
    p = phrase.strip()
    if p.lower() == "may":
        return re.compile(_MAY_MONTH_GUARD, re.IGNORECASE)
    return re.compile(r"(?<![\w])" + re.escape(p) + r"(?![\w])", re.IGNORECASE)


class Categoriser:
    def __init__(self, rules: dict[str, list[str]], commentary_filter: dict | None = None):
        self._compiled: list[tuple[str, str, re.Pattern]] = []
        for cat in CATEGORIES:
            for phrase in rules.get(cat, []):
                self._compiled.append((cat, phrase.strip(), _compile_phrase(phrase)))
        cf = commentary_filter or {}
        self._commentary_terms: list[tuple[str, re.Pattern]] = [
            (p.strip(), _compile_phrase(p)) for p in cf.get("drop_terms", [])
        ]
        self._overrides: list[tuple[str, re.Pattern]] = [
            (p.strip(), _compile_phrase(p)) for p in cf.get("decision_maker_overrides", [])
        ]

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

    def classify_headline_style(self, title: str | None) -> tuple[bool, list[str]]:
        """Non-destructive heuristic check for speculation/opinion phrases in a headline.

        Returns (is_commentary_like, matched_terms). Never hides or deletes an item.
        """
        text = title or ""
        if not text:
            return False, []
        matched = [phrase for phrase, pat in self._commentary_terms if pat.search(text)]
        if not matched:
            return False, []
        if any(pat.search(text) for _, pat in self._overrides):
            return False, matched
        return True, matched

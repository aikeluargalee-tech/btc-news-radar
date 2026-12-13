"""Seen-key tracking and conservative related-story clustering."""
from __future__ import annotations

import hashlib
import re
from datetime import timedelta

from btc_news_radar.normalise import key_hash, parse_iso_z, iso_z

_STOP = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "as", "at", "by", "is", "are",
         "with", "from", "after", "over", "amid", "says", "say", "new", "its", "his", "her", "this", "that"}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def is_duplicate(keys: list[str], seen: dict[str, str]) -> bool:
    return any(key_hash(k) in seen for k in keys)


def register_keys(keys: list[str], seen: dict[str, str], first_seen: str) -> None:
    for k in keys:
        seen.setdefault(key_hash(k), first_seen)


def prune_seen(seen: dict[str, str], now, days: int, max_items: int) -> dict[str, str]:
    cutoff = now - timedelta(days=days)
    kept = {h: ts for h, ts in seen.items() if (parse_iso_z(ts) or now) >= cutoff}
    if len(kept) > max_items:
        newest = sorted(kept.items(), key=lambda kv: kv[1], reverse=True)[:max_items]
        kept = dict(newest)
    return kept


def title_tokens(title: str | None, publisher: str | None = None) -> frozenset[str]:
    t = (title or "").lower()
    # Google News appends " - Publisher" to headlines; drop it so matching uses the headline only.
    if publisher and t.endswith(" - " + publisher.lower()):
        t = t[: -(len(publisher) + 3)]
    return frozenset(w for w in _TOKEN_RE.findall(t) if w not in _STOP and len(w) > 1)


def cluster_id_for(tokens: frozenset[str]) -> str:
    return "cluster:" + hashlib.sha256(" ".join(sorted(tokens)).encode("utf-8")).hexdigest()[:16]


def assign_clusters(new_items: list[dict], archive_items: list[dict], min_tokens: int,
                    min_jaccard: float, lookback: int) -> None:
    """Attach `related_cluster_id` to items that closely match another item's headline.

    Conservative: needs >= min_tokens meaningful words and a high Jaccard overlap. Items are never
    removed or merged; clustering is NOT independent confirmation (syndicated copies share clusters).
    """
    pool = archive_items[:lookback]
    token_cache: dict[int, frozenset[str]] = {}

    def toks(it: dict) -> frozenset[str]:
        k = id(it)
        if k not in token_cache:
            token_cache[k] = title_tokens(it.get("title"), it.get("publisher"))
        return token_cache[k]

    for item in new_items:
        t = toks(item)
        if len(t) < min_tokens:
            continue
        for other in pool + [i for i in new_items if i is not item]:
            ot = toks(other)
            if len(ot) < min_tokens:
                continue
            inter = len(t & ot)
            union = len(t | ot)
            if union and inter / union >= min_jaccard:
                cid = other.get("related_cluster_id") or cluster_id_for(ot)
                other["related_cluster_id"] = cid
                item["related_cluster_id"] = cid
                break

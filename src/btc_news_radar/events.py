"""Deterministic V1.1 urgency triage, credibility classification, and event lifecycle tracking."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from btc_news_radar.normalise import iso_z, parse_iso_z

URGENCY_LEVELS = ("P0_CRITICAL", "P1_HIGH", "P2_MONITOR", "P3_INFO")
CREDIBILITY_CLASSES = ("T1_OFFICIAL", "T2_ESTABLISHED", "T3_DISCOVERY_UNCORROBORATED")
LIFECYCLE_STATES = ("DETECTED", "TRACKING", "CORROBORATED", "RESOLVED_QUIET")

_URGENCY_RANK = {level: idx for idx, level in enumerate(URGENCY_LEVELS)}

_P0_KEYWORDS = (
    "halts withdrawals",
    "suspends withdrawals",
    "withdrawal halt",
    "insolvency",
    "bankruptcy",
    "bank run",
    "bank failure",
    "depeg",
    "de-peg",
    "consensus bug",
    "chain split",
    "inflation bug",
    "critical vulnerability",
    "remote code execution",
    "private keys compromised",
    "ecdsa broken",
    "quantum break",
)

_P1_KEYWORDS = (
    "outage",
    "service disruption",
    "major incident",
    "hack",
    "hacked",
    "exploit",
    "exploited",
    "breach",
    "drained",
    "vulnerability",
    "redemption",
    "redemptions",
    "fomc",
    "federal reserve",
    "cpi",
    "consumer price index",
    "nonfarm payrolls",
    "interest rate",
    "rate cut",
    "rate hike",
    "enforcement",
    "indictment",
    "sanctions",
    "tariff",
    "tariffs",
    "forced selling",
    "liquidation",
    "mt gox",
    "mt. gox",
    "seized bitcoin",
    "sovereign selling",
    "miner capitulation",
    "quantum",
    "post-quantum",
    "cve",
)

_P0_CATEGORIES = {
    "STABLECOIN_LIQUIDITY",
    "EXCHANGE_COUNTERPARTY",
    "PROTOCOL_QUANTUM_SECURITY",
    "CUSTODY_CYBERSECURITY",
    "GEOPOLITICAL_SYSTEMIC",
}

_P1_CATEGORIES = {
    "MACRO_POLICY",
    "MACRO_DATA_RELEASE",
    "REGULATION_LEGAL",
    "WHALE_TREASURY_FLOWS",
    "ETF_INSTITUTIONAL",
}


def _match_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    low = text.lower()
    return [t for t in terms if t in low]


def classify_credibility(tier_or_tiers, independent_source_count: int = 1) -> str:
    """Classify event provenance using only observed source tier and independent source count."""
    if isinstance(tier_or_tiers, str):
        tiers = {tier_or_tiers}
    else:
        tiers = set(tier_or_tiers or ())
    if "T1" in tiers:
        return "T1_OFFICIAL"
    if "T2" in tiers or independent_source_count >= 2:
        return "T2_ESTABLISHED"
    return "T3_DISCOVERY_UNCORROBORATED"


def _item_haystack(item: dict) -> str:
    parts = [
        item.get("title") or "",
        item.get("summary") or "",
        " ".join(item.get("matched_keywords") or []),
    ]
    return " ".join(parts).lower()


def classify_urgency(item: dict, independent_source_count: int = 1) -> str:
    """Assign deterministic P0-P3 triage urgency from source tier, category hints, and keywords."""
    tier = (item.get("source") or {}).get("tier", "T3")
    cats = set(item.get("category_candidates") or ["GENERAL_UNCLASSIFIED"])
    haystack = _item_haystack(item)
    p0_hits = _match_terms(haystack, _P0_KEYWORDS)
    p1_hits = _match_terms(haystack, _P1_KEYWORDS)

    if p0_hits and (cats & _P0_CATEGORIES or tier in {"T1", "T2"} or independent_source_count >= 2):
        return "P0_CRITICAL"
    if tier == "T1" and cats & {"EXCHANGE_COUNTERPARTY", "CUSTODY_CYBERSECURITY", "PROTOCOL_QUANTUM_SECURITY"}:
        if any(term in haystack for term in ("outage", "incident", "vulnerability", "hack", "exploit", "halted")):
            return "P0_CRITICAL"

    if p0_hits or p1_hits:
        return "P1_HIGH"
    if tier == "T1" and (cats & (_P0_CATEGORIES | _P1_CATEGORIES)):
        return "P1_HIGH"

    if tier in {"T1", "T2"} or (cats & (_P0_CATEGORIES | _P1_CATEGORIES | {"BTC_MARKET"})):
        return "P2_MONITOR"

    return "P3_INFO"


def _triage_reasons(group: list[dict], urgency: str, source_ids: list[str], tiers: set[str]) -> list[str]:
    reasons: list[str] = []
    if "T1" in tiers:
        reasons.append("official_t1_source")
    elif "T2" in tiers:
        reasons.append("established_publisher_t2")
    if len(source_ids) >= 2:
        reasons.append(f"multi_source:{len(source_ids)}")
    haystack = " ".join(_item_haystack(it) for it in group)
    p0_hits = _match_terms(haystack, _P0_KEYWORDS)
    p1_hits = _match_terms(haystack, _P1_KEYWORDS)
    for kw in (p0_hits + p1_hits)[:5]:
        reasons.append(f"kw:{kw}")
    if not reasons:
        reasons.append(f"baseline_{urgency.lower()}")
    return reasons


def _event_time(item: dict) -> str:
    return item.get("published_at_utc") or item["first_seen_at_utc"]


def _event_id(cluster_id: str | None, item_ids: list[str], prev_by_cluster: dict, prev_by_item: dict) -> str:
    if cluster_id and cluster_id in prev_by_cluster:
        return prev_by_cluster[cluster_id]["event_id"]
    for iid in item_ids:
        if iid in prev_by_item:
            return prev_by_item[iid]["event_id"]
    seed = cluster_id or min(item_ids)
    return "event:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def build_and_update_events(
    archive_items: list[dict],
    prev_events: list[dict] | None = None,
    now: datetime | None = None,
    resolve_after_hours: int = 48,
) -> list[dict]:
    """Group archived items into persistent triaged events with lifecycle transitions."""
    now_dt = now or datetime.now(timezone.utc)
    if not archive_items:
        return []

    prev_list = prev_events or []
    prev_by_id = {e["event_id"]: e for e in prev_list if isinstance(e, dict) and "event_id" in e}
    prev_by_cluster = {
        e["cluster_id"]: e for e in prev_list
        if isinstance(e, dict) and e.get("cluster_id")
    }
    prev_by_item: dict[str, dict] = {}
    for ev in prev_list:
        if isinstance(ev, dict):
            for iid in ev.get("item_ids") or []:
                prev_by_item[iid] = ev

    groups: dict[str, list[dict]] = {}
    for item in archive_items:
        key = item.get("related_cluster_id") or item["item_id"]
        groups.setdefault(key, []).append(item)

    out: list[dict] = []
    for key, group in groups.items():
        group_sorted = sorted(
            group,
            key=lambda it: (_event_time(it), it["first_seen_at_utc"], it["item_id"]),
            reverse=True,
        )
        lead = group_sorted[0]
        cluster_id = lead.get("related_cluster_id")
        item_ids = [it["item_id"] for it in group_sorted]
        ev_id = _event_id(cluster_id, item_ids, prev_by_cluster, prev_by_item)
        prev_ev = prev_by_id.get(ev_id)

        source_ids = sorted({it["source"]["source_id"] for it in group_sorted})
        tiers = {it["source"]["tier"] for it in group_sorted}
        cat_counts: dict[str, int] = {}
        for it in group_sorted:
            for c in it.get("category_candidates") or ["GENERAL_UNCLASSIFIED"]:
                cat_counts[c] = cat_counts.get(c, 0) + 1
        categories = sorted(cat_counts, key=lambda c: (-cat_counts[c], c))

        first_times = [it["first_seen_at_utc"] for it in group_sorted]
        if prev_ev and prev_ev.get("first_seen_at_utc"):
            first_times.append(prev_ev["first_seen_at_utc"])
        first_seen_s = min(first_times)
        last_seen_s = max(_event_time(it) for it in group_sorted)

        last_dt = parse_iso_z(last_seen_s) or parse_iso_z(lead["first_seen_at_utc"]) or now_dt
        age_hours = max(0.0, (now_dt - last_dt).total_seconds() / 3600.0)

        credibility = classify_credibility(tiers, len(source_ids))
        best_urgency = min(
            (classify_urgency(it, len(source_ids)) for it in group_sorted),
            key=lambda u: _URGENCY_RANK[u],
        )

        prev_first_dt = parse_iso_z(prev_ev["first_seen_at_utc"]) if prev_ev and prev_ev.get("first_seen_at_utc") else None
        tracked_seconds = (now_dt - prev_first_dt).total_seconds() if prev_first_dt else 0.0
        grew = prev_ev is not None and len(group_sorted) > len(prev_ev.get("item_ids") or ())

        if age_hours >= resolve_after_hours:
            lifecycle = "RESOLVED_QUIET"
        elif "T1" in tiers or len(source_ids) >= 2:
            lifecycle = "CORROBORATED"
        elif len(group_sorted) >= 2 or grew or (prev_ev and (prev_ev.get("lifecycle_state") == "TRACKING" or tracked_seconds >= 1800)):
            lifecycle = "TRACKING"
        else:
            lifecycle = "DETECTED"

        out.append({
            "event_id": ev_id,
            "cluster_id": cluster_id,
            "headline": lead.get("title") or "(untitled)",
            "primary_url": lead.get("canonical_url") or lead.get("original_url"),
            "primary_category": categories[0] if categories else "GENERAL_UNCLASSIFIED",
            "categories": categories,
            "urgency": best_urgency,
            "credibility_class": credibility,
            "lifecycle_state": lifecycle,
            "triage_reasons": _triage_reasons(group_sorted, best_urgency, source_ids, tiers),
            "first_seen_at_utc": first_seen_s,
            "last_updated_at_utc": iso_z(last_dt),
            "item_count": len(group_sorted),
            "independent_source_count": len(source_ids),
            "source_ids": source_ids,
            "source_tiers": sorted(tiers),
            "item_ids": item_ids,
        })

    out.sort(
        key=lambda ev: (
            1 if ev["lifecycle_state"] == "RESOLVED_QUIET" else 0,
            _URGENCY_RANK[ev["urgency"]],
            ev["last_updated_at_utc"],
            ev["event_id"],
        )
    )
    # Within same active-flag and urgency tier, keep newest last_updated_at_utc first.
    out.sort(key=lambda ev: ev["last_updated_at_utc"], reverse=True)
    out.sort(key=lambda ev: (1 if ev["lifecycle_state"] == "RESOLVED_QUIET" else 0, _URGENCY_RANK[ev["urgency"]]))
    return out

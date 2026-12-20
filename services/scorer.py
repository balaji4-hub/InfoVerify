import re
from datetime import datetime, timezone
from urllib.parse import urlparse

HIGH_CREDIBILITY_DOMAINS = (
    "wikipedia.org",
    "reuters.com",
    "apnews.com",
    "bbc.com",
    "bbc.co.uk",
    "nasa.gov",
    "who.int",
    "nih.gov",
    "cdc.gov",
    "nature.com",
    "science.org",
    "nytimes.com",
    "theguardian.com",
)

TIER_SCORES = {
    "whitelist": 0.95,
    "trusted": 0.88,
    "neutral": 0.55,
    "watchlist": 0.40,
    "flagged": 0.20,
}


def normalize_domain(url_or_domain: str) -> str:
    """Extract a clean lowercase domain without scheme, port, path, or leading www."""
    raw = (url_or_domain or "").strip().lower()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        host = urlparse(raw).netloc.split(":")[0]
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def get_domain_credibility(url_or_domain: str) -> tuple[float, str, str]:
    """Return (score, tier, origin) checking DB DomainTrust overrides first."""
    domain = normalize_domain(url_or_domain)
    if not domain:
        return 0.5, "neutral", "default"

    try:
        from database.models import DomainTrust

        # Exact match first, then parent-domain match
        parts = domain.split(".")
        candidates = [".".join(parts[i:]) for i in range(max(len(parts) - 1, 1))]
        if domain not in candidates:
            candidates.insert(0, domain)

        rows = DomainTrust.query.filter(DomainTrust.domain.in_(candidates)).all()
        if rows:
            by_domain = {r.domain: r for r in rows}
            for cand in candidates:
                if cand in by_domain:
                    row = by_domain[cand]
                    return round(float(row.credibility_score), 2), row.trust_tier, "override"
    except Exception:
        # Outside Flask app context (e.g. standalone eval scripts)
        pass

    if domain.endswith(".gov") or domain.endswith(".edu"):
        return 0.92, "trusted", "default"
    if any(domain == trusted or domain.endswith(f".{trusted}") for trusted in HIGH_CREDIBILITY_DOMAINS):
        return 0.88, "trusted", "default"
    if domain.endswith(".org"):
        return 0.72, "neutral", "default"
    return 0.55, "neutral", "default"


def score_source_credibility(url: str) -> float:
    """Return a credibility score between 0.2 and 0.95 based on domain."""
    score, _, _ = get_domain_credibility(url)
    return score


def compute_summary_score(claims: list) -> dict:
    """Aggregate per-claim verdicts into an overall report summary scorecard."""
    counts = {
        "Supported": 0,
        "Contradicted": 0,
        "Partially Supported": 0,
        "Insufficient Evidence": 0,
    }
    if not claims:
        return {
            "total": 0,
            "counts": counts,
            "avg_confidence": 0.0,
            "overall_score": 0.0,
            "overall_label": "No Claims",
            "watch_count": 0,
        }

    total = len(claims)
    conf_sum = 0.0
    score_sum = 0.0
    weight_map = {
        "Supported": 1.0,
        "Partially Supported": 0.5,
        "Insufficient Evidence": 0.35,
        "Contradicted": 0.0,
    }
    for claim in claims:
        verdict = claim.verdict if hasattr(claim, "verdict") else claim.get("verdict", "Insufficient Evidence")
        conf = float(claim.confidence_score if hasattr(claim, "confidence_score") else claim.get("confidence", 0.0))
        counts[verdict] = counts.get(verdict, 0) + 1
        conf_sum += conf
        score_sum += weight_map.get(verdict, 0.35)

    overall_score = round((score_sum / total) * 100, 1)
    if counts["Insufficient Evidence"] == total:
        overall_label = "Insufficient Evidence"
    elif overall_score >= 75:
        overall_label = "Mostly Supported"
    elif overall_score >= 45:
        overall_label = "Mixed / Partially Supported"
    else:
        overall_label = "Mostly Contradicted"

    return {
        "total": total,
        "counts": counts,
        "avg_confidence": round(conf_sum / total, 1),
        "overall_score": overall_score,
        "overall_label": overall_label,
        "watch_count": counts["Insufficient Evidence"],
    }


def _extract_year(date_str: str) -> int | None:
    if not date_str or date_str == "Unknown":
        return None
    match = re.search(r"\b(19|20)\d{2}\b", str(date_str))
    return int(match.group(0)) if match else None


def score_claim(evaluated_evidences: list[dict]) -> dict:
    """
    Combine NLI scores, source credibility, and publication recency
    to produce a 4-way verdict, confidence score, and explanation.
    """
    if not evaluated_evidences:
        return {
            "verdict": "Insufficient Evidence",
            "confidence": 0.0,
            "explanation": (
                "No reliable external evidence was found to verify or refute this claim."
            ),
        }

    support_weight = 0.0
    contradict_weight = 0.0
    total_weight = 0.0
    outdated_count = 0
    current_year = datetime.now(timezone.utc).year

    for ev in evaluated_evidences:
        cred = ev["credibility_score"]
        year = _extract_year(ev.get("published_date", ""))
        recency_factor = 1.0
        if year is not None and (current_year - year) > 5:
            recency_factor = 0.85
            outdated_count += 1

        w = cred * recency_factor
        total_weight += w
        support_weight += w * ev["nli"]["entailment"]
        contradict_weight += w * ev["nli"]["contradiction"]

    support_ratio = support_weight / total_weight if total_weight else 0.0
    contradict_ratio = contradict_weight / total_weight if total_weight else 0.0

    # 4-way uncertainty-aware classification
    if support_ratio >= 0.45 and contradict_ratio < 0.25:
        verdict = "Supported"
        confidence = round(support_ratio * 100, 1)
    elif contradict_ratio >= 0.45 and support_ratio < 0.25:
        verdict = "Contradicted"
        confidence = round(contradict_ratio * 100, 1)
    elif support_ratio >= 0.25 and contradict_ratio >= 0.25:
        verdict = "Partially Supported"
        confidence = round(max(support_ratio, contradict_ratio) * 100, 1)
    else:
        verdict = "Insufficient Evidence"
        confidence = round((1.0 - max(support_ratio, contradict_ratio)) * 100, 1)

    sup_cnt = sum(1 for e in evaluated_evidences if e["nli"]["stance"] == "supporting")
    con_cnt = sum(1 for e in evaluated_evidences if e["nli"]["stance"] == "contradicting")
    neu_cnt = len(evaluated_evidences) - sup_cnt - con_cnt

    explanation = (
        f"Evaluated {len(evaluated_evidences)} external source(s): "
        f"{sup_cnt} supporting, {con_cnt} contradicting, {neu_cnt} neutral. "
    )
    if verdict == "Insufficient Evidence":
        explanation += (
            "The retrieved evidence does not strongly confirm or refute the claim, "
            "so it is marked as Insufficient Evidence rather than guessing."
        )
    elif outdated_count > 0:
        explanation += f"Note: {outdated_count} source(s) are older than 5 years."

    return {
        "verdict": verdict,
        "confidence": confidence,
        "explanation": explanation.strip(),
    }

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


def score_source_credibility(url: str) -> float:
    """Return a credibility score between 0.3 and 0.95 based on domain."""
    try:
        domain = urlparse(url).netloc.lower()
    except Exception:
        return 0.5

    if domain.endswith(".gov") or domain.endswith(".edu"):
        return 0.92
    if any(trusted in domain for trusted in HIGH_CREDIBILITY_DOMAINS):
        return 0.88
    if domain.endswith(".org"):
        return 0.72
    return 0.55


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

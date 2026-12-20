from collections import Counter
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func
from database.db import db
from database.models import Claim, DomainTrust, Evidence, FlaggedClaim, Submission, User
from services.scorer import TIER_SCORES, get_domain_credibility, normalize_domain

admin_bp = Blueprint("admin", __name__)

TIER_COLORS = {
    "whitelist": "#10B981",
    "trusted": "#10B981",
    "neutral": "#38BDF8",
    "watchlist": "#F59E0B",
    "flagged": "#EF4444",
}


def build_analytics_chart_data(submissions: list[Submission], verdict_counts: dict) -> dict:
    """Build Chart.js payload for History and Admin dashboards."""
    date_counter = Counter()
    domain_counter = Counter()
    for sub in submissions:
        day_key = sub.created_at.strftime("%Y-%m-%d")
        date_counter[day_key] += 1
        for claim in sub.claims:
            for ev in claim.evidences:
                dom = normalize_domain(ev.source_url)
                if dom:
                    domain_counter[dom] += 1

    sorted_days = sorted(date_counter.items())[-14:]
    top_domains = []
    for dom, count in domain_counter.most_common(7):
        _, tier, _ = get_domain_credibility(dom)
        top_domains.append(
            {
                "domain": dom,
                "count": count,
                "tier": tier,
                "color": TIER_COLORS.get(tier, "#38BDF8"),
            }
        )

    return {
        "verdict_counts": {
            "Supported": verdict_counts.get("Supported", 0),
            "Partially Supported": verdict_counts.get("Partially Supported", 0),
            "Contradicted": verdict_counts.get("Contradicted", 0),
            "Insufficient Evidence": verdict_counts.get("Insufficient Evidence", 0),
        },
        "over_time": {
            "labels": [d for d, _ in sorted_days],
            "counts": [c for _, c in sorted_days],
        },
        "top_domains": top_domains,
    }


def _build_domain_report(query: str) -> dict | None:
    """Compute credibility tier and InfoVerify historical stats for a domain."""
    domain = normalize_domain(query)
    if not domain:
        return None

    score, tier, origin = get_domain_credibility(domain)
    all_evidences = Evidence.query.order_by(Evidence.id.desc()).all()
    matched_evidences = []
    for ev in all_evidences:
        ev_domain = normalize_domain(ev.source_url)
        if ev_domain == domain or ev_domain.endswith(f".{domain}"):
            matched_evidences.append(ev)

    claim_map = {}
    stance_counts = {"supporting": 0, "contradicting": 0, "neutral": 0}
    for ev in matched_evidences:
        stance_counts[ev.stance] = stance_counts.get(ev.stance, 0) + 1
        if ev.claim_id not in claim_map and ev.claim:
            claim_map[ev.claim_id] = ev.claim

    claims = list(claim_map.values())
    verdict_counts = {
        "Supported": 0,
        "Contradicted": 0,
        "Partially Supported": 0,
        "Insufficient Evidence": 0,
    }
    for c in claims:
        verdict_counts[c.verdict] = verdict_counts.get(c.verdict, 0) + 1

    decisive = verdict_counts["Supported"] + verdict_counts["Contradicted"]
    accuracy_score = (
        round((verdict_counts["Supported"] / decisive) * 100, 1)
        if decisive > 0
        else None
    )

    return {
        "domain": domain,
        "credibility_score": score,
        "trust_tier": tier,
        "origin": origin,
        "evidence_count": len(matched_evidences),
        "claim_count": len(claims),
        "stance_counts": stance_counts,
        "verdict_counts": verdict_counts,
        "historical_accuracy": accuracy_score,
        "recent_claims": claims[:15],
    }


@admin_bp.route("/domains")
def domain_lookup():
    """Domain credibility lookup view accessible to logged-in users."""
    if not session.get("user_id"):
        flash("Please log in to look up domain credibility.", "danger")
        return redirect(url_for("auth.login"))

    query = request.args.get("q", "").strip()
    domain_report = _build_domain_report(query) if query else None
    domain_rules = DomainTrust.query.order_by(DomainTrust.updated_at.desc()).all()

    return render_template(
        "admin.html",
        lookup_only=True,
        domain_query=query,
        domain_report=domain_report,
        domain_rules=domain_rules,
        tier_scores=TIER_SCORES,
        total_users=0,
        total_submissions=0,
        total_claims=0,
        verdict_counts={
            "Supported": 0,
            "Contradicted": 0,
            "Partially Supported": 0,
            "Insufficient Evidence": 0,
        },
        recent_submissions=[],
        flagged_claims=[],
    )


@admin_bp.route("/admin/dashboard")
def dashboard():
    """Display system-wide usage statistics, domain controls, and flagged claims."""
    if not session.get("user_id"):
        flash("Please log in to view the dashboard.", "danger")
        return redirect(url_for("auth.login"))

    total_users = User.query.count()
    total_submissions = Submission.query.count()
    total_claims = Claim.query.count()

    verdict_rows = (
        db.session.query(Claim.verdict, func.count(Claim.id))
        .group_by(Claim.verdict)
        .all()
    )
    verdict_counts = {
        "Supported": 0,
        "Contradicted": 0,
        "Partially Supported": 0,
        "Insufficient Evidence": 0,
    }
    for verdict, count in verdict_rows:
        verdict_counts[verdict] = count

    all_submissions = Submission.query.order_by(Submission.created_at.asc()).all()
    recent_submissions = list(reversed(all_submissions))[:10]
    flagged_claims = (
        FlaggedClaim.query.order_by(FlaggedClaim.status.asc(), FlaggedClaim.created_at.desc())
        .limit(30)
        .all()
    )
    domain_rules = DomainTrust.query.order_by(DomainTrust.updated_at.desc()).all()
    query = request.args.get("q", "").strip()
    domain_report = _build_domain_report(query) if query else None
    admin_chart_data = build_analytics_chart_data(all_submissions, verdict_counts)

    return render_template(
        "admin.html",
        lookup_only=False,
        domain_query=query,
        domain_report=domain_report,
        domain_rules=domain_rules,
        tier_scores=TIER_SCORES,
        total_users=total_users,
        total_submissions=total_submissions,
        total_claims=total_claims,
        verdict_counts=verdict_counts,
        recent_submissions=recent_submissions,
        flagged_claims=flagged_claims,
        chart_data=admin_chart_data,
    )


@admin_bp.route("/admin/domains", methods=["POST"])
def upsert_domain_rule():
    """Create or update a domain trust tier / watchlist rule."""
    if not session.get("user_id"):
        flash("Please log in to manage domains.", "danger")
        return redirect(url_for("auth.login"))

    domain = normalize_domain(request.form.get("domain", ""))
    trust_tier = request.form.get("trust_tier", "neutral").strip().lower()
    notes = request.form.get("notes", "").strip()[:255]
    raw_score = request.form.get("credibility_score", "").strip()

    if not domain or "." not in domain:
        flash("Please enter a valid domain name (e.g. reuters.com).", "danger")
        return redirect(url_for("admin.dashboard"))

    if trust_tier not in TIER_SCORES:
        trust_tier = "neutral"

    try:
        cred_score = float(raw_score) if raw_score else TIER_SCORES[trust_tier]
        cred_score = max(0.0, min(1.0, cred_score))
    except ValueError:
        cred_score = TIER_SCORES[trust_tier]

    rule = DomainTrust.query.filter_by(domain=domain).first()
    if rule:
        rule.trust_tier = trust_tier
        rule.credibility_score = cred_score
        rule.notes = notes or rule.notes
        flash(f"Updated trust rule for {domain} ({trust_tier}).", "success")
    else:
        db.session.add(
            DomainTrust(
                domain=domain,
                trust_tier=trust_tier,
                credibility_score=cred_score,
                notes=notes or None,
            )
        )
        flash(f"Added trust rule for {domain} ({trust_tier}).", "success")

    db.session.commit()
    return redirect(url_for("admin.dashboard", q=domain))


@admin_bp.route("/admin/domains/<int:domain_id>/delete", methods=["POST"])
def delete_domain_rule(domain_id: int):
    """Remove a domain trust override."""
    if not session.get("user_id"):
        flash("Please log in to manage domains.", "danger")
        return redirect(url_for("auth.login"))

    rule = DomainTrust.query.get_or_404(domain_id)
    domain_name = rule.domain
    db.session.delete(rule)
    db.session.commit()
    flash(f"Removed trust rule for {domain_name}.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/admin/flags/<int:flag_id>/resolve", methods=["POST"])
def resolve_flag(flag_id: int):
    """Mark a flagged claim as reviewed/resolved."""
    if not session.get("user_id"):
        flash("Please log in to review flags.", "danger")
        return redirect(url_for("auth.login"))

    flag = FlaggedClaim.query.get_or_404(flag_id)
    flag.status = "resolved" if flag.status == "open" else "open"
    db.session.commit()
    flash(f"Flag #{flag.id} marked as {flag.status}.", "success")
    return redirect(url_for("admin.dashboard"))

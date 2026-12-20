import csv
import io
import os
import re
from datetime import date, datetime, timezone
from functools import wraps
from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from pypdf import PdfReader
from werkzeug.utils import secure_filename
from database.db import db
from database.models import Claim, Evidence, FlaggedClaim, Submission, UserApiKey, VerdictHistory
from routes.auth_routes import hash_api_key
from services.claim_extractor import extract_claims
from services.ocr_service import extract_text_from_image
from services.retriever import retrieve_evidence
from services.scorer import (
    compute_summary_score,
    get_domain_credibility,
    normalize_domain,
    score_claim,
    score_source_credibility,
)
from services.scraper_service import scrape_url
from services.verifier import compare_claim_lists, verify_evidence_stance

verify_bp = Blueprint("verify", __name__)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "tiff"}
ALLOWED_DOC_EXTENSIONS = {"pdf", "txt"}
MAX_BATCH_CLAIMS = 15


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to verify content.", "danger")
            return redirect(url_for("auth.login"))
        return f(*args, **kwargs)

    return decorated


def _allowed_file(filename: str, allowed_set: set[str] | None = None) -> bool:
    exts = allowed_set if allowed_set is not None else ALLOWED_EXTENSIONS
    return "." in filename and filename.rsplit(".", 1)[1].lower() in exts


def _extract_sort_key(date_str: str) -> tuple[int, str]:
    """Return a chronological sort key placing Unknown dates last."""
    if not date_str or date_str == "Unknown":
        return (1, "9999-99-99")
    match = re.search(r"\b((?:19|20)\d{2})(?:[-/](\d{1,2}))?(?:[-/](\d{1,2}))?", str(date_str))
    if match:
        y = int(match.group(1))
        m = int(match.group(2)) if match.group(2) else 1
        d = int(match.group(3)) if match.group(3) else 1
        return (0, f"{y:04d}-{m:02d}-{d:02d}")
    return (1, str(date_str))


def _build_timeline(claims: list[Claim]) -> list[dict]:
    """Build a chronological list of evidence sources across all claims."""
    items = []
    for claim in claims:
        for ev in claim.evidences:
            sort_group, sort_date = _extract_sort_key(ev.published_date)
            items.append(
                {
                    "claim_text": claim.claim_text[:100],
                    "source_name": ev.source_name,
                    "source_url": ev.source_url,
                    "published_date": ev.published_date or "Unknown",
                    "stance": ev.stance,
                    "credibility": int(round(ev.credibility_score * 100)),
                    "sort_key": (sort_group, sort_date),
                }
            )
    items.sort(key=lambda x: x["sort_key"])
    for item in items:
        item.pop("sort_key", None)
    return items


def _build_evidence_graph(claims: list[Claim]) -> dict:
    """Build JSON-serializable claim-to-source graph nodes and edges."""
    nodes = []
    edges = []
    source_ids = {}

    for idx, claim in enumerate(claims, start=1):
        c_node_id = f"c-{claim.id}"
        nodes.append(
            {
                "id": c_node_id,
                "type": "claim",
                "label": f"C{idx}",
                "title": claim.claim_text,
                "verdict": claim.verdict,
                "confidence": claim.confidence_score,
            }
        )
        for ev in claim.evidences:
            src_key = ev.source_url
            if src_key not in source_ids:
                s_node_id = f"s-{len(source_ids) + 1}"
                source_ids[src_key] = s_node_id
                nodes.append(
                    {
                        "id": s_node_id,
                        "type": "source",
                        "label": ev.source_name[:28],
                        "title": ev.source_name,
                        "url": ev.source_url,
                        "credibility": int(round(ev.credibility_score * 100)),
                        "date": ev.published_date or "Unknown",
                    }
                )
            edges.append(
                {
                    "from": c_node_id,
                    "to": source_ids[src_key],
                    "stance": ev.stance,
                    "snippet": ev.snippet[:220],
                    "source_name": ev.source_name,
                    "source_url": ev.source_url,
                    "claim_text": claim.claim_text[:140],
                }
            )
    return {"nodes": nodes, "edges": edges}


def _classify_source_provider(source_name: str, source_url: str) -> str:
    """Group evidence items into Wikipedia, Google Fact Check, or DuckDuckGo."""
    name_l = (source_name or "").lower()
    url_l = (source_url or "").lower()
    if "wikipedia.org" in url_l or name_l.startswith("wikipedia:"):
        return "Wikipedia"
    fact_check_markers = (
        "factcheck",
        "fact-check",
        "politifact",
        "snopes",
        "altnews",
        "boomlive",
        "fullfact",
        "leadstories",
        "checkyourfact",
        "fact check",
    )
    if any(m in url_l or m in name_l for m in fact_check_markers):
        return "Google Fact Check"
    return "DuckDuckGo"


def _compute_recency_score(date_str: str) -> int:
    """Convert a publication date string into a 20–100 recency score."""
    if not date_str or date_str == "Unknown":
        return 55
    match = re.search(r"\b(19|20)\d{2}\b", str(date_str))
    if not match:
        return 55
    age = max(0, datetime.now(timezone.utc).year - int(match.group(0)))
    return max(20, min(100, 100 - age * 10))


def _build_result_chart_data(claims: list[Claim], summary: dict) -> dict:
    """Build Chart.js dataset payload for the Verification Result page."""
    providers = ["Wikipedia", "DuckDuckGo", "Google Fact Check"]
    breakdown = {p: {"supporting": 0, "contradicting": 0, "neutral": 0} for p in providers}
    snippet_scores = []

    for claim in claims:
        for ev in claim.evidences:
            provider = _classify_source_provider(ev.source_name, ev.source_url)
            stance = ev.stance if ev.stance in ("supporting", "contradicting", "neutral") else "neutral"
            breakdown[provider][stance] += 1
            if len(snippet_scores) < 8:
                label = ev.source_name.replace("Wikipedia: ", "")
                label = (label[:18] + "...") if len(label) > 21 else label
                snippet_scores.append(
                    {
                        "label": label,
                        "credibility": int(round(ev.credibility_score * 100)),
                        "recency": _compute_recency_score(ev.published_date),
                    }
                )

    return {
        "overall_score": summary["overall_score"],
        "overall_label": summary["overall_label"],
        "avg_confidence": summary["avg_confidence"],
        "verdict_counts": summary["counts"],
        "source_breakdown": {
            "labels": providers,
            "supporting": [breakdown[p]["supporting"] for p in providers],
            "contradicting": [breakdown[p]["contradicting"] for p in providers],
            "neutral": [breakdown[p]["neutral"] for p in providers],
        },
        "credibility_recency": snippet_scores,
    }


def _render_report(
    submission: Submission,
    claims: list[Claim],
    title: str,
    published_date: str = "N/A",
    **extra,
):
    """Render result.html with summary scorecard, timeline, graph, and chart data."""
    summary = compute_summary_score(claims)
    timeline = _build_timeline(claims)
    evidence_graph = _build_evidence_graph(claims)
    result_chart_data = _build_result_chart_data(claims, summary)
    return render_template(
        "result.html",
        submission=submission,
        claims=claims,
        title=title,
        published_date=published_date,
        summary=summary,
        timeline=timeline,
        evidence_graph=evidence_graph,
        chart_data=result_chart_data,
        **extra,
    )


def _evaluate_and_attach_evidence(claim: Claim) -> list[dict]:
    """Run RAG retrieval + NLI + credibility scoring for a single Claim row."""
    evidence_items = retrieve_evidence(claim.claim_text, top_k=4)
    evaluated = []
    for ev in evidence_items:
        nli_result = verify_evidence_stance(claim.claim_text, ev["snippet"])
        cred_score = score_source_credibility(ev["source_url"])

        db.session.add(
            Evidence(
                claim_id=claim.id,
                source_name=ev["source_name"],
                source_url=ev["source_url"],
                snippet=ev["snippet"],
                stance=nli_result["stance"],
                credibility_score=cred_score,
                published_date=ev.get("published_date", "Unknown"),
            )
        )
        evaluated.append(
            {
                "credibility_score": cred_score,
                "published_date": ev.get("published_date", "Unknown"),
                "nli": nli_result,
            }
        )

    verdict_data = score_claim(evaluated)
    claim.verdict = verdict_data["verdict"]
    claim.confidence_score = verdict_data["confidence"]
    claim.explanation = verdict_data["explanation"]
    return evaluated


def _save_submission_and_claims(
    user_id: int,
    input_type: str,
    raw_input: str,
    extracted_text: str,
    explicit_claims: list[str] | None = None,
):
    """Save a submission and verify its factual claims in PostgreSQL."""
    submission = Submission(
        user_id=user_id,
        input_type=input_type,
        raw_input=raw_input,
        extracted_text=extracted_text,
    )
    db.session.add(submission)
    db.session.flush()

    if explicit_claims is not None:
        claim_texts = [c.strip() for c in explicit_claims if c and c.strip()][:MAX_BATCH_CLAIMS]
    else:
        claim_texts = extract_claims(extracted_text, max_claims=MAX_BATCH_CLAIMS)

    claims = []
    for text in claim_texts:
        claim = Claim(submission_id=submission.id, claim_text=text)
        db.session.add(claim)
        db.session.flush()
        _evaluate_and_attach_evidence(claim)
        claims.append(claim)

    db.session.commit()
    return submission, claims


def _extract_document_text(filepath: str, ext: str) -> str:
    """Extract text from a .pdf or .txt uploaded file."""
    if ext == "pdf":
        reader = PdfReader(filepath)
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(p.strip() for p in pages if p.strip()).strip()
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        return f.read().strip()


def _resolve_compare_side(raw_value: str) -> tuple[str, str]:
    """Return (label, extracted_text) for a comparison input (raw text or URL)."""
    value = (raw_value or "").strip()
    if value.lower().startswith(("http://", "https://")):
        scraped = scrape_url(value)
        return scraped.get("title") or value, scraped.get("text") or ""
    return value[:60] + ("..." if len(value) > 60 else ""), value


@verify_bp.route("/verify/text", methods=["POST"])
@login_required
def verify_text():
    text = request.form.get("text", "").strip()
    if not text:
        flash("Please enter some text to verify.", "danger")
        return redirect(url_for("index"))

    try:
        submission, claims = _save_submission_and_claims(
            session["user_id"], "text", text, text
        )
    except Exception as exc:
        db.session.rollback()
        flash(f"Verification failed: {exc}", "danger")
        return redirect(url_for("index"))

    return _render_report(submission, claims, title="Text Submission", published_date="N/A")


@verify_bp.route("/verify/url", methods=["POST"])
@login_required
def verify_url():
    url = request.form.get("url", "").strip()
    if not url:
        flash("Please enter a URL to verify.", "danger")
        return redirect(url_for("index"))

    try:
        scraped = scrape_url(url)
    except Exception as exc:
        flash(f"Could not fetch URL: {exc}", "danger")
        return redirect(url_for("index"))

    if not scraped["text"]:
        flash("No readable article text was found at that URL.", "danger")
        return redirect(url_for("index"))

    try:
        submission, claims = _save_submission_and_claims(
            session["user_id"], "url", url, scraped["text"]
        )
    except Exception as exc:
        db.session.rollback()
        flash(f"Verification failed: {exc}", "danger")
        return redirect(url_for("index"))

    return _render_report(
        submission, claims, title=scraped["title"], published_date=scraped["published_date"]
    )


@verify_bp.route("/verify/image", methods=["POST"])
@login_required
def verify_image():
    file = request.files.get("image")
    if not file or file.filename == "":
        flash("Please select an image file to upload.", "danger")
        return redirect(url_for("index"))

    if not _allowed_file(file.filename, ALLOWED_EXTENSIONS):
        flash("Unsupported file type. Use PNG, JPG, JPEG, WEBP, BMP, or TIFF.", "danger")
        return redirect(url_for("index"))

    os.makedirs(current_app.config["UPLOAD_FOLDER"], exist_ok=True)
    filename = secure_filename(file.filename)
    filepath = os.path.join(current_app.config["UPLOAD_FOLDER"], filename)
    file.save(filepath)

    try:
        extracted = extract_text_from_image(filepath)
    except Exception as exc:
        flash(f"OCR failed: {exc}", "danger")
        return redirect(url_for("index"))

    if not extracted:
        flash("No text could be detected in the uploaded image.", "danger")
        return redirect(url_for("index"))

    try:
        submission, claims = _save_submission_and_claims(
            session["user_id"], "image", filename, extracted
        )
    except Exception as exc:
        db.session.rollback()
        flash(f"Verification failed: {exc}", "danger")
        return redirect(url_for("index"))

    return _render_report(submission, claims, title=f"OCR: {filename}", published_date="N/A")


@verify_bp.route("/verify/batch", methods=["POST"])
@login_required
def verify_batch():
    """Verify multiple newline-separated claims or an uploaded .pdf/.txt document."""
    doc_file = request.files.get("document")
    batch_text = request.form.get("claims_text", "").strip()

    try:
        if doc_file and doc_file.filename:
            if not _allowed_file(doc_file.filename, ALLOWED_DOC_EXTENSIONS):
                flash("Unsupported document type. Upload a .pdf or .txt file.", "danger")
                return redirect(url_for("index"))

            os.makedirs(current_app.config["UPLOAD_FOLDER"], exist_ok=True)
            filename = secure_filename(doc_file.filename)
            ext = filename.rsplit(".", 1)[1].lower()
            filepath = os.path.join(current_app.config["UPLOAD_FOLDER"], filename)
            doc_file.save(filepath)

            extracted = _extract_document_text(filepath, ext)
            if not extracted:
                flash("No readable text could be extracted from that document.", "danger")
                return redirect(url_for("index"))

            submission, claims = _save_submission_and_claims(
                session["user_id"], ext, filename, extracted
            )
            title = f"Document Report ({ext.upper()}): {filename}"
        elif batch_text:
            lines = [ln.strip(" -*\t") for ln in batch_text.splitlines() if ln.strip()]
            if not lines:
                flash("Please paste at least one claim or upload a .pdf/.txt file.", "danger")
                return redirect(url_for("index"))

            submission, claims = _save_submission_and_claims(
                session["user_id"],
                "batch",
                batch_text,
                batch_text,
                explicit_claims=lines,
            )
            title = f"Batch Verification ({len(claims)} claims)"
        else:
            flash("Please paste newline-separated claims or upload a .pdf/.txt file.", "danger")
            return redirect(url_for("index"))
    except Exception as exc:
        db.session.rollback()
        flash(f"Batch/document verification failed: {exc}", "danger")
        return redirect(url_for("index"))

    return _render_report(submission, claims, title=title, published_date="N/A")


@verify_bp.route("/verify/compare", methods=["POST"])
@login_required
def verify_compare():
    """Compare two texts or URLs side by side and highlight shared vs. conflicting claims."""
    raw_a = request.form.get("side_a", "").strip()
    raw_b = request.form.get("side_b", "").strip()

    if not raw_a or not raw_b:
        flash("Please provide both Side A and Side B texts or URLs to compare.", "danger")
        return redirect(url_for("index"))

    try:
        label_a, text_a = _resolve_compare_side(raw_a)
        label_b, text_b = _resolve_compare_side(raw_b)
    except Exception as exc:
        flash(f"Could not fetch comparison source: {exc}", "danger")
        return redirect(url_for("index"))

    if not text_a or not text_b:
        flash("Both sources must contain readable text to compare.", "danger")
        return redirect(url_for("index"))

    try:
        claims_a = extract_claims(text_a, max_claims=8) or [text_a[:280]]
        claims_b = extract_claims(text_b, max_claims=8) or [text_b[:280]]
        comparison = compare_claim_lists(claims_a, claims_b)
        comparison["label_a"] = label_a
        comparison["label_b"] = label_b
        comparison["claims_a"] = claims_a
        comparison["claims_b"] = claims_b

        combined_text = f"--- Side A ({label_a}) ---\n{text_a}\n\n--- Side B ({label_b}) ---\n{text_b}"
        submission = Submission(
            user_id=session["user_id"],
            input_type="compare",
            raw_input=f"{label_a} VS {label_b}",
            extracted_text=combined_text,
        )
        db.session.add(submission)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        flash(f"Comparison failed: {exc}", "danger")
        return redirect(url_for("index"))

    return _render_report(
        submission,
        claims=[],
        title="Side-by-Side Comparison",
        published_date="N/A",
        comparison=comparison,
    )


@verify_bp.route("/claim/<int:claim_id>/reverify", methods=["POST"])
@login_required
def reverify_claim(claim_id: int):
    """Re-run RAG + NLI on fresh evidence and log verdict changes."""
    claim = Claim.query.get_or_404(claim_id)
    if claim.submission.user_id != session["user_id"]:
        flash("You can only re-verify your own claims.", "danger")
        return redirect(url_for("verify.history"))

    prev_verdict = claim.verdict
    prev_conf = claim.confidence_score

    try:
        Evidence.query.filter_by(claim_id=claim.id).delete()
        _evaluate_and_attach_evidence(claim)

        changed = claim.verdict != prev_verdict
        db.session.add(
            VerdictHistory(
                claim_id=claim.id,
                previous_verdict=prev_verdict,
                previous_confidence=prev_conf,
                new_verdict=claim.verdict,
                new_confidence=claim.confidence_score,
                changed=changed,
            )
        )
        db.session.commit()
        if changed:
            flash(
                f"Verdict changed from '{prev_verdict}' to '{claim.verdict}' ({claim.confidence_score}%)!",
                "success",
            )
        else:
            flash(f"Re-verified: verdict remains '{claim.verdict}' ({claim.confidence_score}%).", "info")
    except Exception as exc:
        db.session.rollback()
        flash(f"Re-verification failed: {exc}", "danger")

    return redirect(url_for("verify.view_submission", submission_id=claim.submission_id))


@verify_bp.route("/claim/<int:claim_id>/flag", methods=["POST"])
@login_required
def flag_claim(claim_id: int):
    """Allow a user to dispute/flag a verdict with a reason and optional counter-source URL."""
    claim = Claim.query.get_or_404(claim_id)
    reason = request.form.get("reason", "").strip()
    source_url = request.form.get("source_url", "").strip()

    if not reason:
        flash("Please provide a reason for flagging this verdict.", "danger")
        return redirect(url_for("verify.view_submission", submission_id=claim.submission_id))

    if source_url and not source_url.lower().startswith(("http://", "https://")):
        flash("Counter-source URL must start with http:// or https://.", "danger")
        return redirect(url_for("verify.view_submission", submission_id=claim.submission_id))

    db.session.add(
        FlaggedClaim(
            claim_id=claim.id,
            user_id=session["user_id"],
            reason=reason,
            source_url=source_url or None,
            status="open",
        )
    )
    db.session.commit()
    flash("Claim verdict flagged for admin review. Thank you for the feedback!", "success")
    return redirect(url_for("verify.view_submission", submission_id=claim.submission_id))


@verify_bp.route("/submission/<int:submission_id>/export/csv")
@login_required
def export_csv(submission_id: int):
    """Export a saved verification report as CSV."""
    submission = Submission.query.filter_by(
        id=submission_id, user_id=session["user_id"]
    ).first_or_404()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Submission ID",
            "Input Type",
            "Claim ID",
            "Claim Text",
            "Verdict",
            "Confidence (%)",
            "Explanation",
            "Source Name",
            "Source URL",
            "Stance",
            "Credibility (%)",
            "Published Date",
        ]
    )
    for claim in submission.claims:
        if claim.evidences:
            for ev in claim.evidences:
                writer.writerow(
                    [
                        submission.id,
                        submission.input_type,
                        claim.id,
                        claim.claim_text,
                        claim.verdict,
                        claim.confidence_score,
                        claim.explanation or "",
                        ev.source_name,
                        ev.source_url,
                        ev.stance,
                        int(round(ev.credibility_score * 100)),
                        ev.published_date or "Unknown",
                    ]
                )
        else:
            writer.writerow(
                [
                    submission.id,
                    submission.input_type,
                    claim.id,
                    claim.claim_text,
                    claim.verdict,
                    claim.confidence_score,
                    claim.explanation or "",
                    "",
                    "",
                    "",
                    "",
                    "",
                ]
            )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="infoverify_report_{submission.id}.csv"'
        },
    )


@verify_bp.route("/submission/<int:submission_id>/export/json")
@login_required
def export_json(submission_id: int):
    """Export a saved verification report as JSON."""
    submission = Submission.query.filter_by(
        id=submission_id, user_id=session["user_id"]
    ).first_or_404()
    summary = compute_summary_score(submission.claims)

    payload = {
        "submission_id": submission.id,
        "input_type": submission.input_type,
        "created_at": submission.created_at.isoformat(),
        "summary": summary,
        "claims": [
            {
                "id": c.id,
                "claim_text": c.claim_text,
                "verdict": c.verdict,
                "confidence_score": c.confidence_score,
                "explanation": c.explanation,
                "evidences": [
                    {
                        "source_name": ev.source_name,
                        "source_url": ev.source_url,
                        "snippet": ev.snippet,
                        "stance": ev.stance,
                        "credibility_score": ev.credibility_score,
                        "published_date": ev.published_date,
                    }
                    for ev in c.evidences
                ],
                "verdict_history": [
                    {
                        "previous_verdict": h.previous_verdict,
                        "previous_confidence": h.previous_confidence,
                        "new_verdict": h.new_verdict,
                        "new_confidence": h.new_confidence,
                        "changed": h.changed,
                        "checked_at": h.checked_at.isoformat(),
                    }
                    for h in c.verdict_history
                ],
            }
            for c in submission.claims
        ],
    }

    return Response(
        jsonify(payload).get_data(as_text=True),
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="infoverify_report_{submission.id}.json"'
        },
    )


@verify_bp.route("/submission/<int:submission_id>/print")
@login_required
def print_submission(submission_id: int):
    """Render a print-ready HTML view of a report for Save-as-PDF."""
    submission = Submission.query.filter_by(
        id=submission_id, user_id=session["user_id"]
    ).first_or_404()
    return _render_report(
        submission,
        submission.claims,
        title=f"InfoVerify Report #{submission.id}",
        published_date=submission.created_at.strftime("%Y-%m-%d %H:%M UTC"),
        print_mode=True,
    )


@verify_bp.route("/api/v1/verify", methods=["POST"])
def api_verify():
    """Public REST verification endpoint protected by per-user API key & PG rate limit."""
    raw_key = request.headers.get("X-API-Key", "").strip()
    if not raw_key:
        auth_header = request.headers.get("Authorization", "").strip()
        if auth_header.lower().startswith("bearer "):
            raw_key = auth_header[7:].strip()

    if not raw_key:
        return jsonify({"error": "Missing API key. Pass X-API-Key or Authorization: Bearer <key>."}), 401

    api_key_obj = UserApiKey.query.filter_by(key_hash=hash_api_key(raw_key)).first()
    if not api_key_obj:
        return jsonify({"error": "Invalid API key."}), 401

    today = date.today()
    if api_key_obj.window_date != today:
        api_key_obj.window_date = today
        api_key_obj.request_count = 0

    if api_key_obj.request_count >= api_key_obj.daily_limit:
        resp = jsonify(
            {
                "error": "Daily rate limit exceeded.",
                "daily_limit": api_key_obj.daily_limit,
                "resets_on": str(today),
            }
        )
        resp.status_code = 429
        resp.headers["X-RateLimit-Limit"] = str(api_key_obj.daily_limit)
        resp.headers["X-RateLimit-Remaining"] = "0"
        return resp

    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    url = (data.get("url") or "").strip()

    if not text and not url:
        return jsonify({"error": "Provide either 'text' or 'url' in the JSON request body."}), 400

    try:
        if url:
            scraped = scrape_url(url)
            if not scraped["text"]:
                return jsonify({"error": "No readable text found at the provided URL."}), 400
            raw_input, extracted_text = url, scraped["text"]
        else:
            raw_input, extracted_text = text, text

        api_key_obj.request_count += 1
        api_key_obj.last_used_at = datetime.now(timezone.utc)

        submission, claims = _save_submission_and_claims(
            api_key_obj.user_id, "api", raw_input, extracted_text
        )
        summary = compute_summary_score(claims)
    except Exception as exc:
        db.session.rollback()
        return jsonify({"error": f"Verification failed: {exc}"}), 500

    remaining = max(0, api_key_obj.daily_limit - api_key_obj.request_count)
    resp = jsonify(
        {
            "submission_id": submission.id,
            "summary": summary,
            "claims": [
                {
                    "id": c.id,
                    "claim_text": c.claim_text,
                    "verdict": c.verdict,
                    "confidence_score": c.confidence_score,
                    "explanation": c.explanation,
                    "evidences": [
                        {
                            "source_name": ev.source_name,
                            "source_url": ev.source_url,
                            "stance": ev.stance,
                            "credibility_score": ev.credibility_score,
                            "published_date": ev.published_date,
                        }
                        for ev in c.evidences
                    ],
                }
                for c in claims
            ],
        }
    )
    resp.headers["X-RateLimit-Limit"] = str(api_key_obj.daily_limit)
    resp.headers["X-RateLimit-Remaining"] = str(remaining)
    return resp, 200


@verify_bp.route("/history")
@login_required
def history():
    """Show past submissions, API key management, watch alerts, and domain lookup."""
    user_id = session["user_id"]
    submissions = (
        Submission.query.filter_by(user_id=user_id)
        .order_by(Submission.created_at.desc())
        .all()
    )
    api_key_info = UserApiKey.query.filter_by(user_id=user_id).first()
    new_api_key = session.pop("new_api_key", None)

    watch_claims = 0
    changed_claims = 0
    verdict_counts = {
        "Supported": 0,
        "Partially Supported": 0,
        "Contradicted": 0,
        "Insufficient Evidence": 0,
    }
    for sub in submissions:
        for c in sub.claims:
            verdict_counts[c.verdict] = verdict_counts.get(c.verdict, 0) + 1
            if c.verdict == "Insufficient Evidence":
                watch_claims += 1
            if any(h.changed for h in c.verdict_history):
                changed_claims += 1

    from routes.admin_routes import build_analytics_chart_data

    history_chart_data = build_analytics_chart_data(submissions, verdict_counts)

    return render_template(
        "history.html",
        submissions=submissions,
        api_key_info=api_key_info,
        new_api_key=new_api_key,
        watch_claims=watch_claims,
        changed_claims=changed_claims,
        chart_data=history_chart_data,
    )


@verify_bp.route("/submission/<int:submission_id>")
@login_required
def view_submission(submission_id: int):
    """View a past verification report."""
    submission = Submission.query.filter_by(
        id=submission_id, user_id=session["user_id"]
    ).first_or_404()
    return _render_report(
        submission,
        submission.claims,
        title=f"Saved {submission.input_type.upper()} Report",
        published_date="N/A",
    )

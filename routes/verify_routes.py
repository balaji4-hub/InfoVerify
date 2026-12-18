import os
from functools import wraps
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename
from database.db import db
from database.models import Claim, Evidence, Submission
from services.claim_extractor import extract_claims
from services.ocr_service import extract_text_from_image
from services.retriever import retrieve_evidence
from services.scorer import score_claim, score_source_credibility
from services.verifier import verify_evidence_stance
from services.scraper_service import scrape_url

verify_bp = Blueprint("verify", __name__)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "tiff"}


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to verify content.", "danger")
            return redirect(url_for("auth.login"))
        return f(*args, **kwargs)

    return decorated


def _allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _save_submission_and_claims(user_id: int, input_type: str, raw_input: str, extracted_text: str):
    """Save a submission and its extracted factual claims to PostgreSQL."""
    submission = Submission(
        user_id=user_id,
        input_type=input_type,
        raw_input=raw_input,
        extracted_text=extracted_text,
    )
    db.session.add(submission)
    db.session.flush()  # Get submission.id before committing

    claim_texts = extract_claims(extracted_text)
    claims = []
    for text in claim_texts:
        claim = Claim(submission_id=submission.id, claim_text=text)
        db.session.add(claim)
        db.session.flush()  # Get claim.id for evidence foreign key

        evidence_items = retrieve_evidence(text, top_k=4)
        evaluated = []
        for ev in evidence_items:
            nli_result = verify_evidence_stance(text, ev["snippet"])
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
        claims.append(claim)

    db.session.commit()
    return submission, claims


@verify_bp.route("/verify/text", methods=["POST"])
@login_required
def verify_text():
    text = request.form.get("text", "").strip()
    if not text:
        flash("Please enter some text to verify.", "danger")
        return redirect(url_for("index"))

    submission, claims = _save_submission_and_claims(
        session["user_id"], "text", text, text
    )

    return render_template(
        "result.html",
        submission=submission,
        claims=claims,
        title="Text Submission",
        published_date="N/A",
    )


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

    submission, claims = _save_submission_and_claims(
        session["user_id"], "url", url, scraped["text"]
    )

    return render_template(
        "result.html",
        submission=submission,
        claims=claims,
        title=scraped["title"],
        published_date=scraped["published_date"],
    )


@verify_bp.route("/verify/image", methods=["POST"])
@login_required
def verify_image():
    file = request.files.get("image")
    if not file or file.filename == "":
        flash("Please select an image file to upload.", "danger")
        return redirect(url_for("index"))

    if not _allowed_file(file.filename):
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

    submission, claims = _save_submission_and_claims(
        session["user_id"], "image", filename, extracted
    )

    return render_template(
        "result.html",
        submission=submission,
        claims=claims,
        title=f"OCR: {filename}",
        published_date="N/A",
    )


@verify_bp.route("/history")
@login_required
def history():
    """Show past submissions for the logged-in user."""
    submissions = (
        Submission.query.filter_by(user_id=session["user_id"])
        .order_by(Submission.created_at.desc())
        .all()
    )
    return render_template("history.html", submissions=submissions)


@verify_bp.route("/submission/<int:submission_id>")
@login_required
def view_submission(submission_id: int):
    """View a past verification report."""
    submission = Submission.query.filter_by(
        id=submission_id, user_id=session["user_id"]
    ).first_or_404()
    return render_template(
        "result.html",
        submission=submission,
        claims=submission.claims,
        title=f"Saved {submission.input_type.upper()} Report",
        published_date="N/A",
    )

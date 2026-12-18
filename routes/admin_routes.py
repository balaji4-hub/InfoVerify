from flask import Blueprint, flash, redirect, render_template, session, url_for
from sqlalchemy import func
from database.db import db
from database.models import Claim, Submission, User

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/admin/dashboard")
def dashboard():
    """Display system-wide usage statistics and verdict breakdown."""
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

    recent_submissions = (
        Submission.query.order_by(Submission.created_at.desc()).limit(10).all()
    )

    return render_template(
        "admin.html",
        total_users=total_users,
        total_submissions=total_submissions,
        total_claims=total_claims,
        verdict_counts=verdict_counts,
        recent_submissions=recent_submissions,
    )

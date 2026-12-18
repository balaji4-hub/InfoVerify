from datetime import datetime, timezone
from database.db import db


class User(db.Model):
    """Registered user account."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="user", nullable=False)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    submissions = db.relationship("Submission", backref="user", lazy=True)


class Submission(db.Model):
    """A user-submitted text, URL, or image/document for verification."""

    __tablename__ = "submissions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    input_type = db.Column(db.String(20), nullable=False)  # text, url, image
    raw_input = db.Column(db.Text, nullable=False)
    extracted_text = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

    claims = db.relationship("Claim", backref="submission", lazy=True)


class Claim(db.Model):
    """An individual factual claim extracted from a submission."""

    __tablename__ = "claims"

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(
        db.Integer, db.ForeignKey("submissions.id"), nullable=False
    )
    claim_text = db.Column(db.Text, nullable=False)
    verdict = db.Column(
        db.String(30), default="Insufficient Evidence", nullable=False
    )
    confidence_score = db.Column(db.Float, default=0.0, nullable=False)
    explanation = db.Column(db.Text, nullable=True)

    evidences = db.relationship("Evidence", backref="claim", lazy=True)


class Evidence(db.Model):
    """External evidence retrieved for a specific claim."""

    __tablename__ = "evidences"

    id = db.Column(db.Integer, primary_key=True)
    claim_id = db.Column(db.Integer, db.ForeignKey("claims.id"), nullable=False)
    source_name = db.Column(db.String(255), nullable=False)
    source_url = db.Column(db.Text, nullable=False)
    snippet = db.Column(db.Text, nullable=False)
    stance = db.Column(db.String(30), nullable=False)  # supporting, contradicting, neutral
    credibility_score = db.Column(db.Float, default=0.5, nullable=False)
    published_date = db.Column(db.String(50), nullable=True)

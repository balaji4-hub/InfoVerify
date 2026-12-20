from datetime import date, datetime, timezone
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
    api_key = db.relationship("UserApiKey", backref="user", uselist=False, lazy=True)
    flags = db.relationship("FlaggedClaim", backref="user", lazy=True)


class Submission(db.Model):
    """A user-submitted text, URL, image, batch, or document for verification."""

    __tablename__ = "submissions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    input_type = db.Column(db.String(20), nullable=False)  # text, url, image, batch, pdf, txt, api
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
    verdict_history = db.relationship(
        "VerdictHistory",
        backref="claim",
        lazy=True,
        order_by="VerdictHistory.checked_at.desc()",
    )
    flags = db.relationship(
        "FlaggedClaim",
        backref="claim",
        lazy=True,
        order_by="FlaggedClaim.created_at.desc()",
    )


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


class DomainTrust(db.Model):
    """Admin-managed domain credibility overrides and watchlist entries."""

    __tablename__ = "domain_trust"

    id = db.Column(db.Integer, primary_key=True)
    domain = db.Column(db.String(255), unique=True, nullable=False, index=True)
    trust_tier = db.Column(db.String(30), default="neutral", nullable=False)  # whitelist, trusted, neutral, watchlist, flagged
    credibility_score = db.Column(db.Float, default=0.55, nullable=False)
    notes = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class VerdictHistory(db.Model):
    """Audit trail of claim re-verifications and verdict changes."""

    __tablename__ = "verdict_history"

    id = db.Column(db.Integer, primary_key=True)
    claim_id = db.Column(db.Integer, db.ForeignKey("claims.id"), nullable=False)
    previous_verdict = db.Column(db.String(30), nullable=False)
    previous_confidence = db.Column(db.Float, default=0.0, nullable=False)
    new_verdict = db.Column(db.String(30), nullable=False)
    new_confidence = db.Column(db.Float, default=0.0, nullable=False)
    changed = db.Column(db.Boolean, default=False, nullable=False)
    checked_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class FlaggedClaim(db.Model):
    """User-submitted dispute flags for admin review."""

    __tablename__ = "flagged_claims"

    id = db.Column(db.Integer, primary_key=True)
    claim_id = db.Column(db.Integer, db.ForeignKey("claims.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    source_url = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), default="open", nullable=False)  # open, resolved
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )


class UserApiKey(db.Model):
    """Per-user hashed API key with PostgreSQL-backed daily rate limiting."""

    __tablename__ = "user_api_keys"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    key_prefix = db.Column(db.String(16), nullable=False)
    key_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    daily_limit = db.Column(db.Integer, default=50, nullable=False)
    request_count = db.Column(db.Integer, default=0, nullable=False)
    window_date = db.Column(db.Date, default=date.today, nullable=False)
    last_used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )

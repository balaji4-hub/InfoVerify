import hashlib
import secrets
from datetime import date
import bcrypt
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from database.db import db
from database.models import User, UserApiKey

auth_bp = Blueprint("auth", __name__)


def hash_api_key(raw_key: str) -> str:
    """Return a SHA-256 hex digest for storing or verifying API keys."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


@auth_bp.route("/api-key/generate", methods=["POST"])
def generate_api_key():
    """Generate or rotate the logged-in user's REST API key."""
    user_id = session.get("user_id")
    if not user_id:
        flash("Please log in to manage your API key.", "danger")
        return redirect(url_for("auth.login"))

    raw_key = f"iv_{secrets.token_urlsafe(24)}"
    key_prefix = raw_key[:10]
    key_hash = hash_api_key(raw_key)

    existing = UserApiKey.query.filter_by(user_id=user_id).first()
    if existing:
        existing.key_prefix = key_prefix
        existing.key_hash = key_hash
        existing.request_count = 0
        existing.window_date = date.today()
    else:
        db.session.add(
            UserApiKey(
                user_id=user_id,
                key_prefix=key_prefix,
                key_hash=key_hash,
                daily_limit=50,
                request_count=0,
                window_date=date.today(),
            )
        )

    db.session.commit()
    session["new_api_key"] = raw_key
    flash("New API key generated. Copy it now — it won't be shown again.", "success")
    return redirect(url_for("verify.history"))


@auth_bp.route("/api-key/revoke", methods=["POST"])
def revoke_api_key():
    """Revoke the logged-in user's REST API key."""
    user_id = session.get("user_id")
    if not user_id:
        flash("Please log in to manage your API key.", "danger")
        return redirect(url_for("auth.login"))

    existing = UserApiKey.query.filter_by(user_id=user_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        flash("API key revoked.", "info")
    return redirect(url_for("verify.history"))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a new user account with a bcrypt-hashed password."""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("All fields are required.", "danger")
            return render_template("register.html")

        if User.query.filter((User.username == username) | (User.email == email)).first():
            flash("Username or email already exists.", "danger")
            return render_template("register.html")

        password_hash = bcrypt.hashpw(
            password.encode("utf-8"), bcrypt.gensalt()
        ).decode("utf-8")

        user = User(username=username, email=email, password_hash=password_hash)
        db.session.add(user)
        db.session.commit()

        flash("Registration successful! Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing user and store their session."""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()
        if user and bcrypt.checkpw(
            password.encode("utf-8"), user.password_hash.encode("utf-8")
        ):
            session["user_id"] = user.id
            session["username"] = user.username
            session["role"] = user.role
            flash(f"Welcome back, {user.username}!", "success")
            return redirect(url_for("index"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


@auth_bp.route("/logout")
def logout():
    """Clear the current user session."""
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))

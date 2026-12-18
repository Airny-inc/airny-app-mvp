from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user

from core.verification import (
    generate_link_nonce,
    generate_otp_code,
    generate_verification_token,
    verify_signed_token,
)
from extensions import db, mail, oauth
from models import EmailVerificationToken, User, ensure_utc, utcnow

from .forms import LoginForm, OTPVerifyForm, RegisterForm

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def is_safe_url(target: str) -> bool:
    """Ensure redirect URL is relative to prevent open redirect vulnerabilities."""
    if not target:
        return False
    ref_url = urlsplit(request.host_url)
    test_url = urlsplit(target)
    return test_url.scheme in ("", "http", "https") and (
        test_url.netloc == "" or test_url.netloc == ref_url.netloc
    )


def _post_auth_destination(user: User, next_page: str | None = None) -> str:
    if not user.email_verified:
        return url_for("auth.verify_email")
    if not user.onboarding_completed:
        return url_for("api.onboarding")
    if next_page and is_safe_url(next_page):
        return next_page
    return url_for("api.dashboard")


def issue_email_verification(user: User) -> tuple[EmailVerificationToken, str, str]:
    """Invalidate active tokens, create a new OTP + signed verification link, and send."""
    now = utcnow()
    active_tokens = EmailVerificationToken.query.filter_by(
        user_id=user.id, used_at=None
    ).all()
    for tok in active_tokens:
        tok.used_at = now

    otp_code = generate_otp_code()
    nonce = generate_link_nonce()
    expiry_minutes = int(current_app.config.get("OTP_EXPIRY_MINUTES", 15))
    link_expiry_minutes = int(
        current_app.config.get("VERIFICATION_LINK_EXPIRY_MINUTES", 60)
    )
    token_record = EmailVerificationToken(
        user_id=user.id,
        link_nonce=nonce,
        expires_at=now + timedelta(minutes=expiry_minutes),
        link_expires_at=now + timedelta(minutes=link_expiry_minutes),
        created_at=now,
    )
    token_record.set_otp(otp_code)
    db.session.add(token_record)
    db.session.commit()

    signed_token = generate_verification_token(
        user_id=user.id, email=user.email, nonce=nonce
    )
    verify_url = url_for("auth.verify_email_link", token=signed_token, _external=True)
    mail.send_verification_email(
        email=user.email,
        display_name=user.display_name,
        otp_code=otp_code,
        verify_url=verify_url,
    )
    return token_record, signed_token, verify_url


def _remaining_resend_cooldown(user: User) -> int:
    cooldown_seconds = int(current_app.config.get("OTP_RESEND_COOLDOWN_SECONDS", 60))
    latest = (
        EmailVerificationToken.query.filter_by(user_id=user.id)
        .order_by(EmailVerificationToken.created_at.desc())
        .first()
    )
    if not latest or not latest.created_at:
        return 0
    elapsed = (utcnow() - ensure_utc(latest.created_at)).total_seconds()
    remaining = int(cooldown_seconds - elapsed)
    return max(0, remaining)


def _verify_otp_for_user(user: User, otp_code: str) -> tuple[bool, str]:
    code = (otp_code or "").strip()
    if len(code) != 6 or not code.isdigit():
        return False, "Please enter a valid 6-digit numeric code."

    latest = (
        EmailVerificationToken.query.filter_by(user_id=user.id, used_at=None)
        .order_by(EmailVerificationToken.created_at.desc())
        .first()
    )
    if not latest:
        return False, "No active verification code found. Please request a new code."

    if latest.is_expired():
        return False, "Verification code has expired. Please request a new one."

    max_attempts = int(current_app.config.get("OTP_MAX_ATTEMPTS", 5))
    if latest.attempts >= max_attempts:
        latest.used_at = utcnow()
        db.session.commit()
        return False, "Too many failed attempts. Please request a new code."

    if not latest.check_otp(code):
        latest.attempts += 1
        if latest.attempts >= max_attempts:
            latest.used_at = utcnow()
            db.session.commit()
            return False, "Too many failed attempts. Please request a new code."
        db.session.commit()
        return False, "Invalid verification code. Please check and try again."

    # Mark token used and verify user
    now = utcnow()
    latest.used_at = now
    user.email_verified = True
    # Invalidate any remaining tokens for this user
    for tok in EmailVerificationToken.query.filter_by(
        user_id=user.id, used_at=None
    ).all():
        tok.used_at = now
    db.session.commit()
    return True, "Email verified successfully!"


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(_post_auth_destination(current_user))

    form = LoginForm()
    google_enabled = bool(
        current_app.config.get("GOOGLE_CLIENT_ID")
        and current_app.config.get("GOOGLE_CLIENT_SECRET")
    )

    if form.validate_on_submit():
        email = form.email.data.lower().strip()
        password = form.password.data
        remember = form.remember_me.data

        user = User.query.filter_by(email=email).first()

        if not user or not user.check_password(password):
            if user and not user.password_hash and user.google_id:
                flash(
                    "This account was created using Google. Please click 'Sign in with Google' below.",
                    "warning",
                )
            else:
                flash("Invalid email or password. Please try again.", "danger")
            return render_template(
                "auth/login.html", form=form, google_enabled=google_enabled
            )

        login_user(user, remember=remember)
        flash(f"Welcome back, {user.display_name}!", "success")

        next_page = request.args.get("next")
        return redirect(_post_auth_destination(user, next_page=next_page))

    return render_template("auth/login.html", form=form, google_enabled=google_enabled)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(_post_auth_destination(current_user))

    form = RegisterForm()
    google_enabled = bool(
        current_app.config.get("GOOGLE_CLIENT_ID")
        and current_app.config.get("GOOGLE_CLIENT_SECRET")
    )

    if form.validate_on_submit():
        email = form.email.data.lower().strip()
        name = form.name.data.strip() if form.name.data else ""
        password = form.password.data

        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            if existing_user.password_hash:
                flash(
                    "An account with this email already exists. Please sign in.",
                    "warning",
                )
                return redirect(url_for("auth.login"))
            else:
                # User signed up previously with Google only, add password to their account
                existing_user.set_password(password)
                if name and not existing_user.name:
                    existing_user.name = name
                db.session.commit()
                login_user(existing_user)
                flash(
                    f"Password added to your existing account. Welcome, {existing_user.display_name}!",
                    "success",
                )
                return redirect(_post_auth_destination(existing_user))

        # Create new user
        user = User(
            email=email,
            name=name,
            email_verified=False,
            onboarding_completed=False,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        issue_email_verification(user)
        login_user(user)
        flash(
            f"Account created successfully. Welcome, {user.display_name}! Please verify your email using the 6-digit code or link.",
            "success",
        )
        return redirect(url_for("auth.verify_email"))

    return render_template(
        "auth/register.html", form=form, google_enabled=google_enabled
    )


@auth_bp.route("/verify-email", methods=["GET", "POST"])
@login_required
def verify_email():
    if current_user.email_verified:
        return redirect(_post_auth_destination(current_user))

    # Ensure there is at least one active token if user navigated directly
    active_token = (
        EmailVerificationToken.query.filter_by(user_id=current_user.id, used_at=None)
        .order_by(EmailVerificationToken.created_at.desc())
        .first()
    )
    if not active_token or active_token.is_expired():
        issue_email_verification(current_user)

    form = OTPVerifyForm()
    if request.method == "POST" and form.validate_on_submit():
        ok, message = _verify_otp_for_user(current_user, form.otp_code.data)
        if ok:
            flash(message, "success")
            return redirect(_post_auth_destination(current_user))
        flash(message, "danger")

    cooldown = _remaining_resend_cooldown(current_user)
    cooldown_total = int(current_app.config.get("OTP_RESEND_COOLDOWN_SECONDS", 60))
    return render_template(
        "auth/verify_email.html",
        form=form,
        cooldown_remaining=cooldown,
        cooldown_total=cooldown_total,
        expiry_minutes=int(current_app.config.get("OTP_EXPIRY_MINUTES", 15)),
    )


@auth_bp.post("/verify-email/otp")
@login_required
def verify_email_otp_api():
    if current_user.email_verified:
        return jsonify(
            {
                "ok": True,
                "message": "Email already verified.",
                "redirect_url": _post_auth_destination(current_user),
            }
        )

    raw_json = request.get_json(silent=True)
    payload = raw_json if isinstance(raw_json, dict) else request.form
    otp_code = str(payload.get("otp_code", "")).strip()
    ok, message = _verify_otp_for_user(current_user, otp_code)
    if not ok:
        return jsonify({"ok": False, "error": message}), 400

    return jsonify(
        {
            "ok": True,
            "message": message,
            "redirect_url": _post_auth_destination(current_user),
        }
    )


@auth_bp.post("/verify-email/resend")
@login_required
def resend_verification():
    if current_user.email_verified:
        if request.is_json:
            return jsonify(
                {
                    "ok": True,
                    "message": "Email already verified.",
                    "redirect_url": _post_auth_destination(current_user),
                }
            )
        return redirect(_post_auth_destination(current_user))

    remaining = _remaining_resend_cooldown(current_user)
    if remaining > 0:
        msg = f"Please wait {remaining} seconds before requesting another verification email."
        if request.is_json:
            return jsonify({"ok": False, "error": msg, "retry_after": remaining}), 429
        flash(msg, "warning")
        return redirect(url_for("auth.verify_email"))

    issue_email_verification(current_user)
    cooldown_total = int(current_app.config.get("OTP_RESEND_COOLDOWN_SECONDS", 60))
    if request.is_json:
        return jsonify(
            {
                "ok": True,
                "message": "A new 6-digit code and verification link have been sent.",
                "cooldown": cooldown_total,
            }
        )
    flash("A new 6-digit code and verification link have been sent.", "success")
    return redirect(url_for("auth.verify_email"))


@auth_bp.get("/verify-email/link")
@auth_bp.get("/verify-email/link/<path:token>")
def verify_email_link(token: str | None = None):
    raw_token = token or request.args.get("token", "")
    if not raw_token:
        flash("Missing verification token.", "danger")
        return redirect(
            url_for("auth.verify_email")
            if current_user.is_authenticated
            else url_for("auth.login")
        )

    max_age = int(current_app.config.get("VERIFICATION_LINK_EXPIRY_MINUTES", 60)) * 60
    payload, err = verify_signed_token(raw_token, max_age_seconds=max_age)
    if err == "expired":
        flash(
            "This verification link has expired. Please request a new code or link.",
            "danger",
        )
        return redirect(
            url_for("auth.verify_email")
            if current_user.is_authenticated
            else url_for("auth.login")
        )
    if err or not payload:
        flash("Invalid verification link.", "danger")
        return redirect(
            url_for("auth.verify_email")
            if current_user.is_authenticated
            else url_for("auth.login")
        )

    user = db.session.get(User, int(payload["uid"]))
    token_record = EmailVerificationToken.query.filter_by(
        user_id=payload["uid"], link_nonce=payload["nonce"]
    ).first()

    if not user or not token_record:
        flash("Verification link is invalid or no longer exists.", "danger")
        return redirect(
            url_for("auth.verify_email")
            if current_user.is_authenticated
            else url_for("auth.login")
        )

    if token_record.is_used():
        flash("This verification link has already been used.", "warning")
        if current_user.is_authenticated:
            return redirect(_post_auth_destination(current_user))
        return redirect(url_for("auth.login"))

    if token_record.is_link_expired():
        token_record.used_at = utcnow()
        db.session.commit()
        flash("This verification link has expired. Please request a new one.", "danger")
        return redirect(
            url_for("auth.verify_email")
            if current_user.is_authenticated
            else url_for("auth.login")
        )

    now = utcnow()
    user.email_verified = True
    for tok in EmailVerificationToken.query.filter_by(
        user_id=user.id, used_at=None
    ).all():
        tok.used_at = now
    db.session.commit()

    if not current_user.is_authenticated:
        login_user(user)

    flash("Email verified successfully!", "success")
    return redirect(_post_auth_destination(user))


@auth_bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    logout_user()
    flash("You have been successfully logged out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.get("/google")
def google_login():
    """Initiate Google OAuth2 flow."""
    client_id = current_app.config.get("GOOGLE_CLIENT_ID")
    client_secret = current_app.config.get("GOOGLE_CLIENT_SECRET")

    if not client_id or not client_secret:
        flash(
            "Google Login is not configured yet. Please set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in your .env file.",
            "warning",
        )
        return redirect(url_for("auth.login"))

    # Save 'next' parameter if present to redirect after successful callback
    next_page = request.args.get("next")
    if next_page and is_safe_url(next_page):
        session["oauth_next"] = next_page

    redirect_uri = url_for("auth.google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@auth_bp.get("/google/callback")
def google_callback():
    """Handle the callback from Google OAuth."""
    client_id = current_app.config.get("GOOGLE_CLIENT_ID")
    client_secret = current_app.config.get("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        flash(
            "Google Login is not configured yet. Please set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in your .env file.",
            "warning",
        )
        return redirect(url_for("auth.login"))

    try:
        token = oauth.google.authorize_access_token()
    except Exception as e:
        flash(f"Google authentication failed: {e!s}", "danger")
        return redirect(url_for("auth.login"))

    # Extract user information from OpenID token or userinfo endpoint
    user_info = token.get("userinfo")
    if not user_info:
        try:
            resp = oauth.google.get("https://openidconnect.googleapis.com/v1/userinfo")
            user_info = resp.json()
        except Exception:
            user_info = None

    if not user_info or not user_info.get("email"):
        flash("Could not retrieve email profile from Google account.", "danger")
        return redirect(url_for("auth.login"))

    email = user_info["email"].lower().strip()
    google_id = user_info.get("sub")
    name = user_info.get("name") or user_info.get("given_name")
    avatar_url = user_info.get("picture")
    google_email_verified = bool(user_info.get("email_verified", True))

    # Check if user already exists (only match google_id when non-empty)
    if google_id:
        user = User.query.filter(
            (User.google_id == google_id) | (User.email == email)
        ).first()
    else:
        user = User.query.filter_by(email=email).first()

    if user:
        # Link google_id if account was originally email-only
        if not user.google_id and google_id:
            user.google_id = google_id
        if not user.name and name:
            user.name = name
        if not user.avatar_url and avatar_url:
            user.avatar_url = avatar_url
        if google_email_verified:
            user.email_verified = True
    else:
        # Create new user via Google Sign-In
        user = User(
            email=email,
            name=name,
            google_id=google_id,
            avatar_url=avatar_url,
            email_verified=google_email_verified,
            onboarding_completed=False,
        )
        db.session.add(user)

    db.session.commit()
    login_user(user, remember=True)
    flash(f"Signed in successfully with Google as {user.display_name}!", "success")

    next_page = session.pop("oauth_next", None)
    return redirect(_post_auth_destination(user, next_page=next_page))

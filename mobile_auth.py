"""Opt-in first-party Android authorization. Authlib handles the OAuth grant."""
import logging
import re
from datetime import timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from authlib.integrations.flask_oauth2 import AuthorizationServer
from authlib.oauth2.rfc6749 import ClientMixin, OAuth2Error, grants
from authlib.oauth2.rfc6749.errors import InvalidGrantError
from authlib.oauth2.rfc7636 import CodeChallenge
from flask import abort, current_app, g, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy import delete, select

from account import allow_attempt, csrf
from app import db
from events import utc_datetime
from models import MobileAuthorizationCode, MobileAccessToken, User, utcnow

CLIENT_ID = "sovet-android"
SCOPES = "mobile"
ANDROID_PACKAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+")
ANDROID_FINGERPRINT = re.compile(r"(?:[A-F0-9]{2}:){31}[A-F0-9]{2}")
TOKEN_TYPE = re.compile(r"[A-Za-z0-9._~-]{32,128}")
STATE = re.compile(r"[A-Za-z0-9._~-]{16,128}")
S256_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")


def digest(value):
    return sha256(value.encode("ascii")).hexdigest()


class MobileClient(ClientMixin):
    def __init__(self, callback):
        self.callback = callback

    def get_client_id(self):
        return CLIENT_ID

    def get_default_redirect_uri(self):
        return self.callback

    def check_redirect_uri(self, redirect_uri):
        return redirect_uri == self.callback

    def get_allowed_scope(self, scope):
        return SCOPES if scope in (None, "", SCOPES) else ""

    def check_client_secret(self, client_secret):
        return False

    def check_endpoint_auth_method(self, method, endpoint):
        return method == "none" and endpoint == "token"

    def check_response_type(self, response_type):
        return response_type == "code"

    def check_grant_type(self, grant_type):
        return grant_type == "authorization_code"


class MobileCodeGrant(grants.AuthorizationCodeGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]

    def save_authorization_code(self, code, request):
        now = utcnow()
        db.session.execute(delete(MobileAuthorizationCode).where(MobileAuthorizationCode.expires_at <= now))
        db.session.add(MobileAuthorizationCode(
            digest=digest(code), user_id=request.user.id, session_version=request.user.session_version,
            redirect_uri=request.payload.redirect_uri, code_challenge=request.payload.data["code_challenge"],
            expires_at=now + timedelta(minutes=2),
        ))
        db.session.commit()

    def query_authorization_code(self, code, client):
        if not TOKEN_TYPE.fullmatch(code):
            return None
        row = db.session.scalar(select(MobileAuthorizationCode).where(
            MobileAuthorizationCode.digest == digest(code),
        ).with_for_update())
        return row if row and utc_datetime(row.expires_at) > utcnow() else None

    def authenticate_user(self, authorization_code):
        user = db.session.get(User, authorization_code.user_id)
        return user if user and user.session_version == authorization_code.session_version else None

    def delete_authorization_code(self, authorization_code):
        consumed = db.session.execute(delete(MobileAuthorizationCode).where(
            MobileAuthorizationCode.digest == authorization_code.digest,
        ).returning(MobileAuthorizationCode.digest)).scalar_one_or_none()
        if consumed is None:
            db.session.rollback()
            raise InvalidGrantError("Authorization code already consumed.")
        db.session.commit()


def save_token(token, oauth_request):
    now = utcnow()
    db.session.execute(delete(MobileAccessToken).where(MobileAccessToken.expires_at <= now))
    db.session.add(MobileAccessToken(
        digest=digest(token["access_token"]), user_id=oauth_request.user.id,
        session_version=oauth_request.user.session_version, expires_at=now + timedelta(seconds=token["expires_in"]),
    ))
    # The code is consumed and the token stored in the same transaction.


def load_mobile_token():
    value = request.headers.get("Authorization", "")
    scheme, _, raw = value.partition(" ")
    if scheme.lower() == "bearer" and TOKEN_TYPE.fullmatch(raw):
        token = db.session.get(MobileAccessToken, digest(raw))
        if token and utc_datetime(token.expires_at) > utcnow():
            user = db.session.get(User, token.user_id)
            if user and user.session_version == token.session_version:
                g.mobile_user = user
                g.mobile_token = token
                return None
    response = jsonify(error="authentication_required")
    response.status_code = 401
    response.headers["WWW-Authenticate"] = "Bearer"
    return response


def mobile_ready():
    return bool(current_app.config["MOBILE_AUTH_REDIRECT_URI"])


def init_mobile_auth(app):
    # Authlib can print token dictionaries at DEBUG; suppress that logger on all deployments.
    logging.getLogger("authlib.oauth2.rfc6749.grants.authorization_code").setLevel(logging.WARNING)
    callback = app.config["MOBILE_AUTH_REDIRECT_URI"]
    if callback:
        uri = urlsplit(callback)
        if (uri.scheme != "https" or not uri.hostname or uri.username or uri.password
                or uri.path != "/mobile/callback" or uri.query or uri.fragment or len(callback) > 500):
            raise RuntimeError("MOBILE_AUTH_REDIRECT_URI must be an exact HTTPS /mobile/callback URL")
    package = app.config["MOBILE_ANDROID_PACKAGE"]
    fingerprint = app.config["MOBILE_ANDROID_CERT_SHA256"].upper()
    if (package or fingerprint) and (not callback or not ANDROID_PACKAGE.fullmatch(package)
                                     or not ANDROID_FINGERPRINT.fullmatch(fingerprint)):
        raise RuntimeError("Android App Links require package, SHA-256 certificate fingerprint and HTTPS callback")

    @app.get("/.well-known/assetlinks.json")
    def mobile_assetlinks():
        if not mobile_ready() or not request.is_secure or not package:
            abort(404)
        if request.host.lower() != urlsplit(callback).netloc.lower():
            abort(404)
        return jsonify([{
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app", "package_name": package,
                "sha256_cert_fingerprints": [fingerprint],
            },
        }])

    app.config.update(OAUTH2_SCOPES_SUPPORTED=[SCOPES], OAUTH2_TOKEN_EXPIRES_IN={"authorization_code": 3600})
    authorize = AuthorizationServer(app, query_client=lambda client_id: (
        MobileClient(callback) if callback and client_id == CLIENT_ID else None
    ), save_token=save_token)
    authorize.register_grant(MobileCodeGrant, [CodeChallenge(required=True)])

    @app.after_request
    def mobile_headers(response):
        if request.path.startswith(("/mobile/", "/api/v1/mobile/")):
            response.headers["Referrer-Policy"] = ("same-origin" if request.endpoint == "mobile_authorize"
                                                   else "no-referrer")
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/mobile/authorize", methods=["GET", "POST"])
    def mobile_authorize():
        if not mobile_ready() or not request.is_secure:
            abort(404)
        parameters = request.args
        required = ("client_id", "redirect_uri", "response_type", "state", "code_challenge", "code_challenge_method")
        if (any(len(parameters.getlist(k)) != 1 for k in required)
                or parameters["client_id"] != CLIENT_ID
                or parameters["redirect_uri"] != callback
                or parameters["response_type"] != "code"
                or parameters["code_challenge_method"] != "S256"
                or not S256_CHALLENGE.fullmatch(parameters["code_challenge"])
                or not STATE.fullmatch(parameters["state"])
                or parameters.getlist("scope") not in ([], [SCOPES])
                or any(k not in required and k != "scope" for k in parameters)
                or (request.method == "POST" and set(request.form) != {"csrf_token", "approval"})):
            abort(400)
        if not current_user.is_authenticated:
            session["mobile_after_login"] = url_for("mobile_authorize", **parameters.to_dict())
            return redirect(url_for("login"))
        try:
            grant = authorize.get_consent_grant(end_user=current_user)
        except OAuth2Error:
            abort(400)
        if request.method == "POST":
            if request.form["approval"] not in ("allow", "deny"):
                abort(400)
            if not allow_attempt("mobile-consent", str(current_user.id), 20):
                abort(429)
            return authorize.create_authorization_response(
                grant_user=current_user if request.form["approval"] == "allow" else None, grant=grant,
            )
        return render_template("mobile_authorize.html")

    @app.post("/mobile/token")
    @csrf.exempt
    def mobile_token():
        # This endpoint authenticates an authorization code + PKCE, never a browser session.
        if not mobile_ready() or not request.is_secure:
            return jsonify(error="not_found"), 404
        if request.mimetype != "application/x-www-form-urlencoded" or request.args:
            return jsonify(error="invalid_request"), 400
        if any(len(request.form.getlist(k)) != 1 for k in request.form):
            return jsonify(error="invalid_request"), 400
        if not allow_attempt("mobile-token-ip", request.remote_addr or "unknown", 120):
            return jsonify(error="rate_limited"), 429
        return authorize.create_token_response()

    @app.get("/mobile/callback")
    def mobile_callback():
        if not mobile_ready() or not request.is_secure:
            abort(404)
        return render_template("mobile_callback.html")

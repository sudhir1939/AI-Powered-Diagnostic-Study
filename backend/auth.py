import base64
import hashlib
import hmac
import os
import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

PASSWORD_ITERATIONS = 310_000
ACCESS_TOKEN_MAX_AGE = 60 * 60 * 24 * 7


class InvalidAccessToken(ValueError):
    pass


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS,
    )
    return "$".join([
        "pbkdf2_sha256",
        str(PASSWORD_ITERATIONS),
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    ])


def verify_password(password: str, stored_password: str) -> bool:
    try:
        algorithm, iterations, encoded_salt, encoded_digest = stored_password.split("$")
    except ValueError:
        return hmac.compare_digest(password, stored_password)

    if algorithm != "pbkdf2_sha256":
        return False

    salt = base64.urlsafe_b64decode(encoded_salt)
    expected = base64.urlsafe_b64decode(encoded_digest)
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        int(iterations),
    )
    return hmac.compare_digest(actual, expected)


def _token_serializer() -> URLSafeTimedSerializer:
    secret = os.getenv("TOKEN_SECRET")
    if not secret:
        if os.getenv("VERCEL"):
            raise RuntimeError("TOKEN_SECRET must be configured for Vercel.")
        secret = "local-development-only-secret"
    elif os.getenv("VERCEL") and len(secret) < 32:
        raise RuntimeError("TOKEN_SECRET must be at least 32 characters on Vercel.")
    return URLSafeTimedSerializer(secret, salt="gapfinder-access-token")


def create_access_token(user_id: int) -> str:
    return _token_serializer().dumps({"user_id": user_id})


def read_access_token(token: str) -> int:
    try:
        payload = _token_serializer().loads(token, max_age=ACCESS_TOKEN_MAX_AGE)
        return int(payload["user_id"])
    except (BadSignature, SignatureExpired, KeyError, TypeError, ValueError) as error:
        raise InvalidAccessToken("Invalid or expired access token.") from error

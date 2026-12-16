import hashlib
import hmac
import secrets


_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 310_000
_MIN_ITERATIONS = 100_000
_MAX_ITERATIONS = 600_000


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _ITERATIONS
    )
    return f"{_ALGORITHM}${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password, encoded):
    try:
        algorithm, raw_iterations, salt_hex, expected = encoded.split("$")
        iterations = int(raw_iterations)
        if (
            algorithm != _ALGORITHM
            or not _MIN_ITERATIONS <= iterations <= _MAX_ITERATIONS
        ):
            return False
        salt = bytes.fromhex(salt_hex)
        expected_bytes = bytes.fromhex(expected)
    except (AttributeError, ValueError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual, expected_bytes)

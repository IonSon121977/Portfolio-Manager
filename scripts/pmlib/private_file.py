"""
private_file.py -- the part of the snapshot that shows what is owned, encrypted for the dashboard.

The repo and the page are public, so weights, exposure and the portfolio's change go to
docs/data/private.json only in encrypted form (AES-256-GCM; key = PBKDF2-SHA256 of the
DASHBOARD_PASSWORD secret). The browser decrypts it with the password typed there; the password is
in no file. Anyone can download the file and try passwords on their own computer, therefore a
minimum length, a slow key derivation and a new salt in every run.
Without a (long enough) password nothing private is written at all.
"""

import base64
import json
import os
import unicodedata

from .core import DATA_DIR, log, save_json

PRIVATE_F     = DATA_DIR / "private.json"
MIN_LENGTH    = 14
ITERATIONS    = 600_000
_BLOCK        = 8192        # padded to multiples of this, so the size tells nothing


def _password(raw) -> bytes:
    return unicodedata.normalize("NFKC", str(raw or "").strip()).encode("utf-8")


def encrypt(data: dict, password: str, iterations: int = ITERATIONS) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    text = json.dumps(data).encode("utf-8")
    text += b" " * (-len(text) % _BLOCK)
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=SHA256(), length=32, salt=salt, iterations=iterations).derive(_password(password))
    b64 = lambda b: base64.b64encode(b).decode("ascii")                            # noqa: E731
    return {"v": 1, "iterations": iterations, "salt": b64(salt), "iv": b64(iv),
            "data": b64(AESGCM(key).encrypt(iv, text, None))}


def publish(data: dict, password=None, path=None) -> list:
    """Write private.json. Returns health issues (same shape as health._issue); says nothing private."""
    raw = os.environ.get("DASHBOARD_PASSWORD", "") if password is None else password
    n = len(_password(raw).decode("utf-8"))
    if n == 0:
        problem = "DASHBOARD_PASSWORD secret is not set"
    elif n < MIN_LENGTH:
        problem = f"DASHBOARD_PASSWORD secret is shorter than {MIN_LENGTH} characters"
    else:
        try:
            save_json(path or PRIVATE_F, encrypt(data, raw))
            log.info("Private part saved (encrypted)")
            return []
        except Exception as e:
            problem = "encryption failed (" + type(e).__name__ + ")"
    log.warning("  Private part of the dashboard not updated: " + problem)
    return [{"key": "private-part", "scope": "snapshot",
             "message": "Private part of the dashboard was not updated: " + problem + "."}]

"""API-key generation and hashing utilities.

Design notes (see also ADR-012 in docs/decisions.md):
- Keys are long random secrets produced by secrets.token_urlsafe (32 bytes = 256 bits
  of entropy), so SHA-256 hashing is safe: brute-forcing the preimage is infeasible.
- SHA-256 would NOT be safe for human-chosen passwords because passwords have low
  entropy and SHA-256 is fast — an attacker can try billions of guesses per second.
  Passwords need a slow, salted algorithm (bcrypt, Argon2).
- The plaintext key is returned ONCE to the caller and never stored here or logged.
"""

import hashlib
import secrets

# Prefix makes gateway keys recognisable in logs and distinguishes them from
# LLM provider keys.  Example: "tg_Zq3rF8..."
_KEY_PREFIX = "tg_"
# 32 bytes = 256 bits of entropy before base64 encoding; url-safe characters only.
_KEY_BYTES = 32


def generate_api_key() -> tuple[str, str, str]:
    """Return (plaintext_key, key_prefix, key_hash).

    - plaintext_key : the full secret shown to the user exactly once.
    - key_prefix    : first 8 characters (shown in the UI for identification).
    - key_hash      : SHA-256 hex digest stored in the database.

    The caller must present plaintext_key to the user immediately and discard it.
    Only key_hash should be persisted.
    """
    random_part = secrets.token_urlsafe(_KEY_BYTES)
    plaintext = _KEY_PREFIX + random_part
    prefix = plaintext[:8]
    digest = hash_api_key(plaintext)
    return plaintext, prefix, digest


def hash_api_key(plaintext: str) -> str:
    """Return the SHA-256 hex digest of a plaintext API key.

    Used both when creating a key (to store the hash) and when authenticating
    (to look up an incoming key by its hash).
    """
    return hashlib.sha256(plaintext.encode()).hexdigest()

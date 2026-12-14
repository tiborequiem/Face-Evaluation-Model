"""Password hashing (stdlib scrypt) and SFace 128-D cosine similarity."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import math
import secrets
from typing import Optional, Sequence

from app.config import FACE_EMBEDDING_DIM, SFACE_COSINE_THRESHOLD

MAX_PROFILE_IMAGE_BYTES = 256 * 1024  # 256 KB decoded portrait limit

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Hash a plaintext password using hashlib.scrypt with a random 16-byte hex salt."""
    if not password:
        raise ValueError("Password must not be empty.")
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    ).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of plaintext password against a stored scrypt hash."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    _, salt, expected_hex = parts
    try:
        expected_bytes = bytes.fromhex(expected_hex)
    except ValueError:
        return False
    computed = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=len(expected_bytes),
    )
    return hmac.compare_digest(computed, expected_bytes)


def normalize_embedding(embedding: Sequence[float]) -> list[float]:
    """Validate and L2-normalize a 128-D SFace embedding vector."""
    if len(embedding) != FACE_EMBEDDING_DIM:
        raise ValueError(
            f"Face embedding must have exactly {FACE_EMBEDDING_DIM} dimensions; got {len(embedding)}."
        )
    vec = [float(x) for x in embedding]
    if any(not math.isfinite(x) for x in vec):
        raise ValueError("Face embedding must contain only finite numbers.")
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        raise ValueError("Face embedding norm must be non-zero.")
    return [x / norm for x in vec]


def cosine_similarity(emb_a: Sequence[float], emb_b: Sequence[float]) -> float:
    """Compute L2-normalized cosine similarity in [-1.0, 1.0]."""
    norm_a = normalize_embedding(emb_a)
    norm_b = normalize_embedding(emb_b)
    dot = sum(a * b for a, b in zip(norm_a, norm_b))
    return max(-1.0, min(1.0, dot))


def verify_face_embedding(
    stored_embedding: Sequence[float],
    candidate_embedding: Sequence[float],
    threshold: float = SFACE_COSINE_THRESHOLD,
) -> tuple[bool, float]:
    """Compare candidate embedding against enrolled embedding using SFace threshold."""
    similarity = cosine_similarity(stored_embedding, candidate_embedding)
    return (similarity >= threshold, round(similarity, 6))


def serialize_embedding(embedding: Sequence[float]) -> str:
    """Normalize and serialize a 128-D embedding as compact JSON."""
    normalized = normalize_embedding(embedding)
    return json.dumps([round(x, 8) for x in normalized], separators=(",", ":"))


def deserialize_embedding(raw: str) -> list[float]:
    """Parse a JSON-encoded face embedding from SQLite storage."""
    data = json.loads(raw)
    return normalize_embedding(data)


def normalize_profile_image(raw: Optional[str]) -> Optional[str]:
    """Validate and normalize a base64 JPEG/PNG profile photo into a safe data URI."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    declared_mime: Optional[str] = None
    b64_payload = cleaned
    if cleaned.startswith("data:"):
        header, sep, body = cleaned.partition(",")
        if not sep or ";base64" not in header.lower():
            raise ValueError("profile_image data URI must use base64 encoding.")
        declared_mime = header[5:].split(";", 1)[0].strip().lower()
        if declared_mime not in ("image/jpeg", "image/jpg", "image/png"):
            raise ValueError("profile_image must be a JPEG or PNG image.")
        b64_payload = body.strip()

    try:
        decoded = base64.b64decode(b64_payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("profile_image is not valid base64 data.") from exc

    if not decoded:
        raise ValueError("profile_image must not be empty.")
    if len(decoded) > MAX_PROFILE_IMAGE_BYTES:
        raise ValueError(
            f"profile_image exceeds maximum size of {MAX_PROFILE_IMAGE_BYTES // 1024} KB."
        )

    if decoded.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif decoded.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    else:
        raise ValueError("profile_image bytes must be a valid JPEG or PNG image.")

    canonical_b64 = base64.b64encode(decoded).decode("ascii")
    return f"data:{mime};base64,{canonical_b64}"


def decode_profile_image(data_uri: str) -> tuple[bytes, str]:
    """Decode a stored profile_image data URI into (raw_bytes, media_type)."""
    normalized = normalize_profile_image(data_uri)
    if normalized is None:
        raise ValueError("Empty profile image.")
    header, _, b64_payload = normalized.partition(",")
    mime = header[5:].split(";", 1)[0]
    return base64.b64decode(b64_payload), mime

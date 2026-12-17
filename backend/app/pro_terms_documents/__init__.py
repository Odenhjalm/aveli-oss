
import hashlib
from pathlib import Path

_ROOT = Path(__file__).resolve().parent

DOCUMENTS = {
    "9b219dbf55faef9726a0ca0f2cea042deb58b39abb8b5312fa20cdbc07925747": "review-policy-v1.md",
    "55bba90ff0b749565d8b44205f92e2aab2e98b5ac7f362d8a71d63f80726f6e2": "review-policy-v2.md",
}


def verified_text(document_sha256):
    """Return the exact text whose bytes hash to document_sha256, or None."""
    name = DOCUMENTS.get(document_sha256)
    if name is None:
        return None
    try:
        data = (_ROOT / name).read_bytes()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != document_sha256:
        return None
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None

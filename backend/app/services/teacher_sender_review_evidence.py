"""Read back the two attended local decisions. No issue, renewal or dispatch."""

from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from .teacher_sender_catalog import TeacherSenderBlocked, _uuid
from .teacher_sender_entitlement import _decode, _require, parse_pair
from .teacher_sender_review import REQUESTS


# Synthetic fingerprints. No operator credentials or signed receipts are shipped.
REVIEWER = "e73e12f2c85355f843333696d4a086b102314ae3"
OPERATOR = "bd8549e76b1b20ae98e92f5c23aadfcd03f0df1e"
_RECEIPT = "2db5dde5cc75cc95951ff2758aa7ab91950af4067e2551384322a0293c301c2e"


@dataclass(frozen=True, slots=True, repr=False)
class ReviewHistory:
    approved_count: int
    window_elapsed: bool


def _bytes(value: object) -> bytes:
    _require(isinstance(value, str))
    try:
        decoded = base64.b64decode(value, validate=True)
    except ValueError:
        decoded = None
    if decoded is None or base64.b64encode(decoded).decode("ascii") != value:
        raise TeacherSenderBlocked("sender_assignment_unauthorized")
    return decoded


def read_history(raw: bytes, proposals: tuple[bytes, bytes], account: str) -> ReviewHistory:
    """Require an exact receipt match, including unsigned fields.

    The short-lived operator only acknowledged the review. Neither the file,
    its embedded key nor a successful check here can authorize a publisher.
    """
    _require(hashlib.sha256(raw).hexdigest() == _RECEIPT)
    record = _decode(raw)
    _require(record.keys() == {
        "status", "binding", "statement", "recorded_at", "expires",
        "operator_signature", "operator_public_key", "operator_code",
        "consumed_operations", "sender_rights",
    })
    _require(record["status"] == "pending_independent_verification")
    _require(record["operator_code"] == OPERATOR)
    for field in ("consumed_operations", "sender_rights"):
        _require(type(record[field]) is int and record[field] == 0)
    stamp, expiry = record["recorded_at"], record["expires"]
    now = time.time()
    _require(type(stamp) is int and type(expiry) is int)
    _require(0 < stamp <= now and 0 < expiry - stamp <= 240)

    statement = _bytes(record["statement"])
    digest = hashlib.sha256(statement).digest()
    _require(digest.hex() == record["binding"])
    data = _decode(statement)
    _require(data.keys() == {
        "scope", "session", "account", "reviewer", "service", "expires",
        "requests", "operations", "predecessors", "authorized",
    })
    _require(data["scope"] == "aveli.tsi.b01.attended-review.v1")
    nonce = data["session"]
    _require(isinstance(nonce, str) and nonce == nonce.upper() and _uuid(nonce.lower()).version == 4)
    _require(data["account"] == account and data["reviewer"] == REVIEWER)
    _require(type(data["expires"]) is int and data["expires"] == expiry)
    pair = parse_pair(*proposals)
    _require(tuple(item.digest for item in pair) == REQUESTS)
    _require(data["requests"] == list(REQUESTS))
    _require(data["operations"] == [str(item.operation_id) for item in pair])
    prior = data["predecessors"]
    _require(prior == [[0, 0], [0, 0]] and all(type(n) is int for row in prior for n in row))
    _require(data["authorized"] == [True, True] and all(x is True for x in data["authorized"]))

    public = _bytes(record["operator_public_key"])
    sig = _bytes(record["operator_signature"])
    _require(len(public) == 65 and public[0] == 4 and len(sig) == 64)
    _require(hashlib.sha256(OPERATOR.encode("ascii") + public).hexdigest() == data["service"])
    message = b"aveli.tsi.b01.operator.v1:" + digest + bytes.fromhex("".join(REQUESTS)) + b"11"
    der = utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
        key.verify(der, message, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        pass
    else:
        return ReviewHistory(approved_count=2, window_elapsed=now >= expiry)
    raise TeacherSenderBlocked("sender_assignment_unauthorized")

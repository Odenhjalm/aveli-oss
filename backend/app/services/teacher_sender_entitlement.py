
from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from .teacher_sender_catalog import (
    _RESERVED,
    _address,
    _display_name,
    _unique_fields,
    _uuid,
    TeacherSenderBlocked,
)

_ENVIRONMENT = "isolated local TSI verification"
_PURPOSE = "isolated_teacher_mail_capture"
MAX_DOCUMENT_BYTES = 8192
# The operator cannot select a trust path in the request, argv, or environment.
_SYSTEM_CONFIG = Path("/private/etc" if sys.platform == "darwin" else "/etc")
_AUTHORITY = _SYSTEM_CONFIG / "aveli" / "tsi" / "local"
_REQUEST_FIELDS = {
    "format", "environment", "purpose", "case", "subject_id", "operation_id",
    "assignment_id", "generation", "revision", "predecessor", "address", "display_name",
}


@dataclass(frozen=True, slots=True, repr=False)
class AssignmentRequest:
    operation_id: UUID
    subject_id: UUID
    assignment_id: UUID
    generation: UUID
    case: str
    address: str
    display_name: str
    digest: str


def _require(condition: bool) -> None:
    if not condition:
        raise TeacherSenderBlocked("sender_assignment_unauthorized")


def _decode(raw: bytes) -> dict:
    _require(0 < len(raw) <= MAX_DOCUMENT_BYTES)
    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        document = None
    if not isinstance(document, dict):
        raise TeacherSenderBlocked("sender_catalog_invalid")
    return document


def parse_request(raw: bytes) -> AssignmentRequest:
    request = _decode(raw)
    _require(request.keys() == _REQUEST_FIELDS)
    _require(request["format"] == "aveli.tsi.assignment-request.v1")
    _require(request["environment"] == _ENVIRONMENT and request["purpose"] == _PURPOSE)
    _require(request["case"] in ("incumbent", "new_teacher"))
    _require(type(request["revision"]) is int and request["revision"] == 1)
    prior = request["predecessor"]
    _require(isinstance(prior, dict) and prior.keys() == {
        "assignment_revision", "invalidation_revision",
    })
    _require(all(type(value) is int and value == 0 for value in prior.values()))
    address = _address(request["address"])
    _require(address == request["address"] and address.partition("@")[0] not in _RESERVED)
    operation = _uuid(request["operation_id"])
    subject = _uuid(request["subject_id"])
    assignment = _uuid(request["assignment_id"])
    generation = _uuid(request["generation"])
    _require(len({operation, subject, assignment, generation}) == 4)
    return AssignmentRequest(
        operation, subject, assignment, generation, request["case"], address,
        _display_name(request["display_name"]), hashlib.sha256(raw).hexdigest(),
    )


def _read_authority(operation: UUID) -> bytes:
    return _system_reference(f"{operation}.json")


def _system_reference(name: str) -> bytes:
    """Resolve the system-owned reference outside the writer's private files."""
    _require(name == "b01-review.json" or name == f"{_uuid(name.removesuffix('.json'))}.json")
    # A writable parent would let the caller replace the complete reference.
    try:
        _require(os.getuid() == os.geteuid() != 0)
        for directory in reversed((_AUTHORITY, *_AUTHORITY.parents)):
            info = directory.lstat()
            _require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0)
            _require(not (info.st_mode & 0o022) and not os.access(directory, os.W_OK))
        path = _AUTHORITY / name
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1)
            _require(not (info.st_mode & 0o027) and not os.access(path, os.W_OK))
            return stream.read(MAX_DOCUMENT_BYTES + 1)
    except OSError:
        pass
    raise TeacherSenderBlocked("teacher_authority_unavailable")


def _check_claim(claim: dict, request: AssignmentRequest, now: int) -> None:
    _require(_uuid(claim["issuer_id"]) != request.subject_id)
    _require(claim["request_sha256"] == request.digest)
    _require(claim["active"] is True)
    start, end = claim["valid_from"], claim["valid_until"]
    _require(type(start) is int and type(end) is int and start <= now < end)


def _check_authority(raw: bytes, request: AssignmentRequest) -> ec.EllipticCurvePublicKey:
    data = _decode(raw)
    _require(data.keys() == {"format", "operation_id", "business", "operator"})
    _require(data["format"] == "aveli.tsi.local-authority.v1")
    _require(_uuid(data["operation_id"]) == request.operation_id)
    business, operator = data["business"], data["operator"]
    common = {"issuer_id", "request_sha256", "active", "valid_from", "valid_until"}
    _require(isinstance(business, dict) and business.keys() == common | {"assignment_current"})
    _require(isinstance(operator, dict) and operator.keys() == common | {
        "operator_id", "public_key", "permission",
    })
    now = int(time.time())
    _check_claim(business, request, now)
    _check_claim(operator, request, now)
    _require(business["assignment_current"] is True)
    _require(operator["permission"] == "execute_local_sender_assignment")
    operator_id = _uuid(operator["operator_id"])
    _require(operator_id not in {request.subject_id, _uuid(business["issuer_id"]),
                                  _uuid(operator["issuer_id"])})
    key = operator["public_key"]
    _require(isinstance(key, str) and len(key) == 66 and key.startswith(("02", "03")))
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(key))
    except ValueError:
        pass
    raise TeacherSenderBlocked("sender_assignment_unauthorized")


def _verify_operators(
    requests: tuple[AssignmentRequest, ...], answer: Callable[[bytes], bytes]
) -> None:
    references = [_read_authority(req.operation_id) for req in requests]
    keys = [_check_authority(raw, req) for raw, req in zip(references, requests, strict=True)]
    for authority, key in zip(references, keys, strict=True):
        challenge = b"aveli.tsi.b01.v1:" + hashlib.sha256(authority).digest() + secrets.token_bytes(32)
        try:
            signature = answer(challenge)
            _require(isinstance(signature, bytes) and 0 < len(signature) <= 72)
            key.verify(signature, challenge, ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError, OSError, EOFError):
            pass
        else:
            continue
        raise TeacherSenderBlocked("sender_assignment_unauthorized")

    for req, original in zip(requests, references, strict=True):
        latest = _read_authority(req.operation_id)
        _require(latest == original)
        _check_authority(latest, req)


def verify_local_pair(
    incumbent: bytes, new_teacher: bytes, *, answer: Callable[[bytes], bytes]
) -> None:
    _verify_operators(parse_pair(incumbent, new_teacher), answer)


def parse_pair(incumbent: bytes, new_teacher: bytes) -> tuple[AssignmentRequest, AssignmentRequest]:
    first, second = parse_request(incumbent), parse_request(new_teacher)
    _require(first.case == "incumbent" and second.case == "new_teacher")
    _require(first.address != second.address)
    identifiers = {
        identifier for req in (first, second)
        for identifier in (req.subject_id, req.operation_id, req.assignment_id, req.generation)
    }
    _require(len(identifiers) == 8)
    return first, second

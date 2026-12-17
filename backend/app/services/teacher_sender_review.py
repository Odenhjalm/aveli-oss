
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import sys
import tempfile
import time
from collections.abc import Callable

from .teacher_sender_catalog import _uuid
from .teacher_sender_entitlement import (
    _decode, _require, _system_reference, parse_pair,
)

# These synthetic fingerprints grant no authority. No proposal files are bundled.
REQUESTS = (
    "d7ebb965b4bbcab434444fb23894a7497d787294c92b0f2caa76500061e68009",
    "fec4624dfdda45a268ef75838e080227f82718be8fb077cc0b04b4880af37216",
)
SCOPE = "aveli.tsi.b01.isolated-review.v1"
CHOICES = (b"00", b"01", b"10", b"11")


def _encode(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def presentation(raw: tuple[bytes, bytes], expires_at: int) -> bytes:
    pair = parse_pair(*raw)
    _require(tuple(item.digest for item in pair) == REQUESTS)
    return _encode({
        "expires_at": expires_at,
        "rows": [{
            "case": item.case, "subject_id": str(item.subject_id),
            "operation_id": str(item.operation_id), "digest": item.digest,
            "address": item.address, "display_name": item.display_name + " på Aveli",
        } for item in pair],
    })


@dataclass(frozen=True, repr=False)
class Delegation:
    digest: bytes
    business: int
    operator: int
    starts: int
    expires: int


def scope_request() -> dict:
    """An inert request for the independent manager, never a credential."""
    return {
        "scope": SCOPE, "requests": list(REQUESTS), "predecessors": [[0, 0], [0, 0]],
        "grant_id": None, "issuer_id": None, "business_uid": None, "operator_uid": None,
        "valid_from": None, "valid_until": None, "active": False,
    }


def current() -> Delegation:
    raw = _system_reference("b01-review.json")
    record = _decode(raw)
    _require(record.keys() == scope_request().keys())
    _require(record["scope"] == SCOPE and record["active"] is True)
    _require(_uuid(record["issuer_id"]) != _uuid(record["grant_id"]))
    _require(record["requests"] == list(REQUESTS))
    # A grant may attest only the original, unadvanced predecessor of each case.
    _require(_encode(record["predecessors"]) == _encode(scope_request()["predecessors"]))
    business, operator = record["business_uid"], record["operator_uid"]
    _require(all(type(uid) is int and 0 < uid < 2**31 for uid in (business, operator)))
    _require(business != operator)
    start, end = record["valid_from"], record["valid_until"]
    _require(type(start) is int and type(end) is int and start <= time.time() < end)
    return Delegation(hashlib.sha256(raw).digest(), business, operator, start, end)


def _peer(connection: socket.socket, local: int, remote: int) -> None:
    """Darwin authenticates both endpoints of the connected local stream."""
    _require(sys.platform == "darwin" and connection.family == socket.AF_UNIX)
    _require(os.getuid() == os.geteuid() == local != remote)
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    status = ctypes.CDLL(None).getpeereid(connection.fileno(), ctypes.byref(uid), ctypes.byref(gid))
    _require(status == 0 and uid.value == remote)


def _receive(connection: socket.socket, length: int) -> bytes:
    data = b""
    while len(data) < length:
        chunk = connection.recv(length - len(data))
        _require(bool(chunk))
        data += chunk
    return data


def _private_directory(directory: Path) -> None:
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid())
    _require(stat.S_IMODE(info.st_mode) == 0o700)


def _record(path: Path, grant: Delegation) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid())
        _require(stat.S_IMODE(info.st_mode) == 0o600)
        data = _decode(stream.read(8193))
    _require(data.keys() == {"scope", "mandate_sha256", "recorded_at", "decisions"})
    _require(data["scope"] == SCOPE and data["mandate_sha256"] == grant.digest.hex())
    stamp = data["recorded_at"]
    _require(type(stamp) is int and grant.starts <= stamp <= time.time() and stamp < grant.expires)
    decisions = data["decisions"]
    _require(isinstance(decisions, dict) and decisions.keys() == set(REQUESTS))
    _require(all(type(value) is bool for value in decisions.values()))
    return bytes(49 if decisions[digest] else 48 for digest in REQUESTS)


def _publish(path: Path, grant: Delegation, choice: bytes) -> None:
    # One no-replace publication. A receipt lost after publication is read back.
    payload = _encode({
        "scope": SCOPE, "mandate_sha256": grant.digest.hex(), "recorded_at": int(time.time()),
        "decisions": {digest: bit == 49 for digest, bit in zip(REQUESTS, choice, strict=True)},
    })
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        _require(current() == grant)
        try:
            os.link(name, path)
        except FileExistsError:
            _require(_record(path, grant) == choice)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.unlink(name)


def operate(connection: socket.socket, directory: Path) -> None:
    """Independent operator side. No subject data or private keys on the wire."""
    grant = current()
    _peer(connection, grant.operator, grant.business)
    _private_directory(directory)
    path = directory / "b01.json"
    previous = _record(path, grant)
    challenge = grant.digest + secrets.token_bytes(32)
    connection.sendall(challenge + (previous or b"--"))
    response = _receive(connection, len(challenge) + 2)
    choice = response[-2:]
    _require(response[:-2] == challenge and choice in CHOICES)
    _require(current() == grant)
    if previous is None:
        _publish(path, grant, choice)
    _require(_record(path, grant) == choice and current() == grant)
    connection.sendall(b"OK" + response)


def review(
    connection: socket.socket,
    read_pair: Callable[[], tuple[bytes, bytes]],
    decide: Callable[[bytes], bytes],
    directory: Path,
) -> tuple[bytes, bool]:
    """Business side. Only an independently authenticated operator can acknowledge."""
    grant = current()
    _peer(connection, grant.business, grant.operator)
    offer = _receive(connection, 66)
    challenge, previous = offer[:64], offer[64:]
    _require(challenge[:32] == grant.digest and previous in (*CHOICES, b"--"))
    originals = read_pair()
    view = presentation(originals, grant.expires)
    # Neither a unilateral operator claim nor a single local file can skip
    # confirmation. Only identical prior records survive a lost final reply.
    _private_directory(directory)
    path = directory / "b01.json"
    voted = _record(path, grant)
    _require(previous == b"--" or previous == voted)
    matched = previous != b"--" and previous == voted
    choice = previous if matched else decide(view)
    _require(choice in CHOICES and read_pair() == originals and current() == grant)
    _require(voted is None or choice == voted)
    if voted is None:
        _publish(path, grant, choice)
    _require(_record(path, grant) == choice and current() == grant)
    response = challenge + choice
    connection.sendall(response)
    _require(_receive(connection, len(response) + 2) == b"OK" + response)
    _require(current() == grant and _record(path, grant) == choice)
    return choice, matched

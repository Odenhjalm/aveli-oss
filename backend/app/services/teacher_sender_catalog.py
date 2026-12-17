"""Private, read-only view of operator-managed teacher sender assignments.

The independent authority supplies approved revisions in order. A candidate
cannot approve its own changes, remove retired names, or move to another
environment. The dispatch fence must separately authorize the exact raw digest.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import InitVar, dataclass
from pathlib import Path
from types import MappingProxyType
from uuid import UUID


_DOMAIN = "example.invalid"
_RESERVED = frozenset({
    "support", "info", "no-reply", "noreply", "postmaster", "abuse", "admin",
    "administrator", "security", "privacy", "recovery", "mailer-daemon", "bounce",
})
_LOCAL_PART = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", re.ASCII)
_ENVIRONMENT = re.compile(r"[a-z][a-z0-9_-]{0,62}", re.ASCII)
_CHANGE_FIELDS = frozenset({
    "revision", "previous", "subject_id", "tenure_id", "operator_id",
    "approval_id", "status", "address", "display_name",
})
PROSPECTIVE_FORMAT = "aveli.tsi.sender-catalog.v2"
_PROSPECTIVE_FIELDS = (_CHANGE_FIELDS - {"tenure_id"}) | {"generation", "assignment_revision"}
_VALIDATED_CATALOG = object()
_REASON_CODES = frozenset({
    "sender_catalog_invalid", "sender_catalog_unreadable", "sender_catalog_environment_mismatch",
    "sender_catalog_history_mismatch", "sender_address_invalid",
    "sender_display_name_invalid", "sender_assignment_unauthorized",
    "sender_address_reserved", "sender_assignment_not_registered",
    "sender_assignment_missing", "sender_assignment_inactive",
    "teacher_control_unavailable", "teacher_rollout_blocked",
    "teacher_support_unverified", "teacher_source_unauthorized",
    "teacher_role_inactive", "teacher_tenure_changed", "teacher_assignment_changed",
    "teacher_authority_unavailable", "teacher_handoff_uncertain",
    "teacher_email_headers_invalid", "teacher_email_fields_invalid",
})


class TeacherSenderBlocked(Exception):
    """Only allowlisted diagnostic codes may reach delivery logs."""

    def __init__(self, reason: str) -> None:
        self.reason = (
            reason if type(reason) is str and reason in _REASON_CODES else "teacher_sender_blocked"
        )
        super().__init__(self.reason)


@dataclass(frozen=True, slots=True, repr=False)
class SenderGeneration:
    """Opaque identity of one independently approved assignment, never an Auth tenure."""

    value: UUID

    def __post_init__(self) -> None:
        if type(self.value) is not UUID or not self.value.int:
            raise TeacherSenderBlocked("sender_catalog_invalid")


@dataclass(frozen=True, slots=True, repr=False)
class CatalogAuthority:

    environment: str
    revision_digests: tuple[str, ...]
    authorized_operators: frozenset[UUID]
    approved_changes: Mapping[UUID, str]
    reserved_addresses: frozenset[str]
    published_checkpoint: tuple[int, str] | None = None
    format: str | None = None

    def __post_init__(self) -> None:
        # A caller retaining the raw configuration containers cannot change
        # already-issued approvals between validation of two catalog entries.
        if ((self.format is not None and self.format != PROSPECTIVE_FORMAT)
                or not isinstance(self.revision_digests, tuple)
                or not isinstance(self.authorized_operators, frozenset)
                or not isinstance(self.approved_changes, Mapping)
                or not isinstance(self.reserved_addresses, frozenset)):
            raise TeacherSenderBlocked("teacher_authority_unavailable")
        if self.published_checkpoint is not None:
            checkpoint = self.published_checkpoint
            if (not isinstance(checkpoint, tuple) or len(checkpoint) != 2
                    or type(checkpoint[0]) is not int or not 1 <= checkpoint[0] <= len(self.revision_digests)
                    or not isinstance(checkpoint[1], str) or not re.fullmatch("[0-9a-f]{64}", checkpoint[1])
                    or self.revision_digests[checkpoint[0] - 1] != checkpoint[1]):
                raise TeacherSenderBlocked("sender_catalog_history_mismatch")
        object.__setattr__(self, "approved_changes", MappingProxyType(dict(self.approved_changes)))


@dataclass(frozen=True, slots=True, repr=False)
class TeacherSenderAssignment:
    subject_id: UUID
    tenure_id: UUID | None
    revision: int
    status: str
    address: str
    display_name: str
    generation: SenderGeneration | None = None

    @property
    def from_header(self) -> str:
        return f"{self.display_name} på Aveli <{self.address}>"


def change_digest(
    environment: str, change: Mapping[str, object], *, format: str | None = None,
) -> str:
    """Fingerprint a change for independent review, including the target."""
    data = json.dumps(
        [environment, change] if format is None else [format, environment, change],
        sort_keys=True, ensure_ascii=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("ascii")
    return hashlib.sha256(data).hexdigest()


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise TeacherSenderBlocked("sender_catalog_invalid")
    return fields


def _uuid(value: object) -> UUID:
    if isinstance(value, str):
        try:
            parsed = UUID(value)
        except ValueError:
            pass
        else:
            if parsed.int and str(parsed) == value:
                return parsed
    raise TeacherSenderBlocked("sender_catalog_invalid")


def _address(value: object) -> str:
    if isinstance(value, str) and value.isascii():
        local, separator, domain = value.lower().partition("@")
        if (separator and domain == _DOMAIN and len(local) <= 64
                and _LOCAL_PART.fullmatch(local)):
            return f"{local}@{domain}"
    raise TeacherSenderBlocked("sender_address_invalid")


def _display_name(value: object) -> str:
    # Store only an approved personal name. The Swedish suffix is server-owned.
    # Limiting separators to between letters also excludes quoted-address syntax.
    if isinstance(value, str) and 1 <= len(value) <= 80:
        if (unicodedata.normalize("NFC", value) == value
                and not value.casefold().endswith(" på aveli")
                and value[0].isalpha() and value[-1].isalpha()):
            for index, char in enumerate(value):
                if char.isalpha():
                    continue
                if char not in " -'’" or not value[index - 1].isalpha():
                    break
            else:
                return value
    raise TeacherSenderBlocked("sender_display_name_invalid")


def _validate_generation(
    assignment: TeacherSenderAssignment,
    prior: TeacherSenderAssignment | None,
    registered: set[SenderGeneration],
) -> None:
    generation = assignment.generation
    if generation is None or type(assignment.revision) is not int:
        raise TeacherSenderBlocked("sender_catalog_invalid")
    if assignment.status == "pending":
        if generation in registered or assignment.revision != (prior.revision + 1 if prior else 1):
            raise TeacherSenderBlocked("sender_catalog_history_mismatch")
        registered.add(generation)
    elif (prior is None or prior.generation != generation
          or prior.revision != assignment.revision or prior.address != assignment.address
          or prior.display_name != assignment.display_name
          or prior.status not in ("pending", "active")
          or (assignment.status == "active" and prior.status != "pending")):
        raise TeacherSenderBlocked("sender_assignment_not_registered")


@dataclass(frozen=True, slots=True, repr=False)
class TeacherSenderCatalog:
    environment: str
    revision: int
    digest: str
    _assignments: Mapping[UUID, TeacherSenderAssignment]
    _validated: InitVar[object]

    def __post_init__(self, _validated: object) -> None:
        if _validated is not _VALIDATED_CATALOG:
            raise TeacherSenderBlocked("sender_catalog_invalid")

    @classmethod
    def load_file(
        cls, path: str | Path, *, environment: str, authority: CatalogAuthority,
    ) -> TeacherSenderCatalog:
        if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
            raise TeacherSenderBlocked("sender_catalog_unreadable")
        try:
            encoded = Path(path).read_bytes()
        except (OSError, ValueError):
            # OS error payloads often contain the private filename.
            encoded = None
        if encoded is None:
            raise TeacherSenderBlocked("sender_catalog_unreadable")
        return cls._load_bytes(encoded, environment=environment, authority=authority)

    @classmethod
    def load(
        cls, raw: str, *, environment: str, authority: CatalogAuthority,
    ) -> TeacherSenderCatalog:
        if not isinstance(raw, str):
            raise TeacherSenderBlocked("sender_catalog_invalid")
        try:
            encoded = raw.encode("utf-8")
        except UnicodeError:
            encoded = None
        if encoded is None:
            raise TeacherSenderBlocked("sender_catalog_invalid")
        return cls._load_bytes(encoded, environment=environment, authority=authority)

    @classmethod
    def _load_bytes(
        cls, encoded: bytes, *, environment: str, authority: CatalogAuthority,
    ) -> TeacherSenderCatalog:
        if (not isinstance(environment, str) or not _ENVIRONMENT.fullmatch(environment)
                or not isinstance(authority, CatalogAuthority)
                or authority.environment != environment):
            raise TeacherSenderBlocked("sender_catalog_environment_mismatch")
        try:
            data = json.loads(encoded.decode("utf-8"), object_pairs_hook=_unique_fields)
        except (ValueError, UnicodeError, RecursionError):
            # JSONDecodeError.doc / UnicodeDecodeError.object contain the input.
            # Raise our diagnostic outside the handler to discard that context.
            data = None
        prospective = authority.format == PROSPECTIVE_FORMAT
        fields = {"environment", "revisions", "format"} if prospective else {"environment", "revisions"}
        if not isinstance(data, dict) or data.keys() != fields or data.get("format") != authority.format:
            raise TeacherSenderBlocked("sender_catalog_invalid")
        if data["environment"] != environment:
            raise TeacherSenderBlocked("sender_catalog_environment_mismatch")
        changes = data["revisions"]
        if (not isinstance(changes, list) or not changes
                or len(changes) != len(authority.revision_digests)):
            raise TeacherSenderBlocked("sender_catalog_history_mismatch")

        reserved = {_address(address) for address in authority.reserved_addresses}
        reserved.update(f"{name}@{_DOMAIN}" for name in _RESERVED)
        assignments: dict[UUID, TeacherSenderAssignment] = {}
        used_addresses: set[str] = set()
        used_approvals: set[UUID] = set()
        generations: set[SenderGeneration] = set()
        change_fields = _PROSPECTIVE_FIELDS if prospective else _CHANGE_FIELDS
        published_revision = authority.published_checkpoint[0] if authority.published_checkpoint else 0
        previous_digest = None
        for revision, change in enumerate(changes, start=1):
            if not isinstance(change, dict) or change.keys() != change_fields:
                raise TeacherSenderBlocked("sender_catalog_invalid")
            if (type(change["revision"]) is not int or change["revision"] != revision
                    or change["previous"] != previous_digest):
                raise TeacherSenderBlocked("sender_catalog_history_mismatch")
            subject = _uuid(change["subject_id"])
            operator = _uuid(change["operator_id"])
            approval = _uuid(change["approval_id"])
            address = _address(change["address"])
            name = _display_name(change["display_name"])
            status = change["status"]
            if status not in ("pending", "active", "inactive", "retired"):
                raise TeacherSenderBlocked("sender_catalog_invalid")
            # Validate every field before canonical hashing, including numbers
            # that JSON decodes to non-finite floats on exponent overflow.
            tenure = None if prospective else _uuid(change["tenure_id"])
            generation = SenderGeneration(_uuid(change["generation"])) if prospective else None
            if prospective and type(change["assignment_revision"]) is not int:
                raise TeacherSenderBlocked("sender_catalog_invalid")

            previous_digest = change_digest(environment, change, format=authority.format)
            if authority.revision_digests[revision - 1] != previous_digest:
                raise TeacherSenderBlocked("sender_catalog_history_mismatch")
            if (approval in used_approvals or (prospective and operator == subject)
                    or (revision > published_revision and operator not in authority.authorized_operators)
                    or authority.approved_changes.get(approval) != previous_digest):
                raise TeacherSenderBlocked("sender_assignment_unauthorized")
            if address in reserved:
                raise TeacherSenderBlocked("sender_address_reserved")

            prior = assignments.get(subject)
            new_address = prior is None or prior.address != address
            if new_address and address in used_addresses:
                raise TeacherSenderBlocked("sender_address_reserved")
            if prior and prior.status == "retired" and prior.address == address:
                raise TeacherSenderBlocked("sender_address_reserved")
            if prospective:
                assignment = TeacherSenderAssignment(
                    subject, None, change["assignment_revision"], status, address, name,
                    generation,
                )
                _validate_generation(assignment, prior, generations)
            else:
                if status != "pending" and (prior is None or new_address or prior.tenure_id != tenure):
                    raise TeacherSenderBlocked("sender_assignment_not_registered")
                assignment = TeacherSenderAssignment(subject, tenure, revision, status, address, name)

            used_approvals.add(approval)
            used_addresses.add(address)
            assignments[subject] = assignment
        return cls(
            environment, len(changes), hashlib.sha256(encoded).hexdigest(),
            MappingProxyType(assignments), _VALIDATED_CATALOG,
        )

    def assignment_for(self, subject_id: UUID) -> TeacherSenderAssignment:
        if not isinstance(subject_id, UUID):
            raise TeacherSenderBlocked("sender_assignment_missing")
        assignment = self._assignments.get(subject_id)
        if assignment is None:
            raise TeacherSenderBlocked("sender_assignment_missing")
        if assignment.status != "active":
            raise TeacherSenderBlocked("sender_assignment_inactive")
        return assignment

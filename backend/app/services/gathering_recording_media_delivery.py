
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal, Protocol
from urllib.parse import urlsplit


MEDIA_POLICY_VERSION = "recording_media_operational_policy_v1"
MEDIA_PLAYBACK_PROFILE = "recording_replay_hls_v1"
RANGE_READINESS_APPLICABILITY = "not_required"
DOWNLOAD_READINESS_APPLICABILITY = "not_required"

_HLS_PLAYLIST_CONTENT_TYPE = "application/vnd.apple.mpegurl"
_HLS_SEGMENT_CONTENT_TYPE = "video/mp2t"
_OPAQUE_MEMBER_URI_PREFIX = "aveli-media-member:"
# The one placeholder a caller-supplied member-URI template must carry exactly
# once; it is filled with the already-validated opaque member reference.
MEMBER_URI_TEMPLATE_TOKEN = "{member_reference}"
_SAFE_REASON_RE = re.compile(r"^[a-z][a-z0-9_]{2,127}$")
_SAFE_MEMBER_REFERENCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_URI_ATTRIBUTE_RE = re.compile(r'(?P<prefix>\bURI=)"(?P<uri>[^"]+)"', re.IGNORECASE)

DeliveryPurpose = Literal["readiness_probe", "governed_delivery"]
DeliveryFailureOutcome = Literal[
    "rejected",
    "retryable",
    "reconciliation_required",
]
MediaOutputMemberKind = Literal[
    "entry_manifest",
    "media_playlist",
    "segment",
]


class RecordingMediaDeliveryFailure(RuntimeError):

    def __init__(
        self,
        outcome: DeliveryFailureOutcome,
        reason_code: str,
    ) -> None:
        if _SAFE_REASON_RE.fullmatch(reason_code) is None:
            reason_code = "recording_media_delivery_failure_unclassified"
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code


class RecordingMediaDeliveryAdapterFailure(RuntimeError):
    """Typed adapter failure whose reason must contain no private coordinates."""

    def __init__(
        self,
        outcome: DeliveryFailureOutcome,
        reason_code: str,
    ) -> None:
        if _SAFE_REASON_RE.fullmatch(reason_code) is None:
            reason_code = "recording_media_delivery_adapter_failure_unclassified"
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True)
class RecordingMediaDeliveryRequest:
    """Exact Media/output-family request with opaque authorization context."""

    media_id: str
    processing_attempt_id: str
    output_family_id: str
    purpose: DeliveryPurpose
    authorization_context: object = field(repr=False, compare=False)

    def validate(self) -> None:
        if self.purpose not in {"readiness_probe", "governed_delivery"}:
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_purpose_invalid",
            )
        for value in (
            self.media_id,
            self.processing_attempt_id,
            self.output_family_id,
        ):
            if not _is_safe_opaque_identifier(value):
                raise RecordingMediaDeliveryFailure(
                    "rejected",
                    "recording_media_delivery_request_identity_invalid",
                )


@dataclass(frozen=True, slots=True)
class GovernedMediaOutputMember:
    """Logical family member; no bucket, object path, URL, or token is present."""

    member_reference: str
    kind: MediaOutputMemberKind
    logical_uri: str | None
    content_type: str
    byte_count: int
    sha256_digest: str = field(repr=False)

    def validate(self) -> None:
        if _SAFE_MEMBER_REFERENCE_RE.fullmatch(self.member_reference) is None:
            raise _invalid_family("recording_media_delivery_member_reference_invalid")
        expected_content_type = (
            _HLS_SEGMENT_CONTENT_TYPE
            if self.kind == "segment"
            else _HLS_PLAYLIST_CONTENT_TYPE
        )
        if (
            self.kind
            not in {
                "entry_manifest",
                "media_playlist",
                "segment",
            }
            or self.content_type != expected_content_type
        ):
            raise _invalid_family("recording_media_delivery_member_type_invalid")
        if self.kind == "entry_manifest":
            if self.logical_uri is not None:
                raise _invalid_family(
                    "recording_media_delivery_entry_manifest_uri_invalid"
                )
        elif not _is_safe_relative_member_uri(self.logical_uri):
            raise _invalid_family("recording_media_delivery_member_uri_invalid")
        if self.byte_count <= 0:
            raise _invalid_family("recording_media_delivery_member_size_invalid")
        if not _is_sha256(self.sha256_digest):
            raise _invalid_family("recording_media_delivery_member_integrity_invalid")


@dataclass(frozen=True, slots=True)
class GovernedRecordingMediaOutputFamily:
    """Current Media-owned HLS family returned by the metadata-only resolver."""

    media_id: str
    processing_attempt_id: str
    output_family_id: str
    lifecycle_state: str
    is_current: bool
    entry_member_reference: str
    members: tuple[GovernedMediaOutputMember, ...]
    policy_version: str = MEDIA_POLICY_VERSION
    playback_profile: str = MEDIA_PLAYBACK_PROFILE

    def validate_for(self, request: RecordingMediaDeliveryRequest) -> None:
        for value in (
            self.media_id,
            self.processing_attempt_id,
            self.output_family_id,
        ):
            if not _is_safe_opaque_identifier(value):
                raise _invalid_family(
                    "recording_media_delivery_family_identity_invalid"
                )
        if (
            self.media_id != request.media_id
            or self.processing_attempt_id != request.processing_attempt_id
            or self.output_family_id != request.output_family_id
        ):
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_stale_or_conflicting_family",
            )
        if not self.is_current:
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_output_family_not_current",
            )
        if self.lifecycle_state == "deleted":
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_media_deleted",
            )
        permitted_states = (
            {"validating", "ready"}
            if request.purpose == "readiness_probe"
            else {"ready"}
        )
        if self.lifecycle_state not in permitted_states:
            outcome: DeliveryFailureOutcome = (
                "rejected"
                if self.lifecycle_state
                in {
                    "intake_requested",
                    "intake_rejected",
                    "ingesting",
                    "processing",
                    "validating",
                    "failed",
                    "deleted",
                }
                else "reconciliation_required"
            )
            raise RecordingMediaDeliveryFailure(
                outcome,
                "recording_media_delivery_lifecycle_not_deliverable",
            )
        if (
            self.policy_version != MEDIA_POLICY_VERSION
            or self.playback_profile != MEDIA_PLAYBACK_PROFILE
        ):
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_policy_or_profile_conflict",
            )
        if not self.members:
            raise _invalid_family("recording_media_delivery_family_empty")

        references: set[str] = set()
        logical_uris: set[str] = set()
        entry_count = 0
        segment_count = 0
        for member in self.members:
            member.validate()
            if member.member_reference in references:
                raise _invalid_family(
                    "recording_media_delivery_member_reference_conflict"
                )
            references.add(member.member_reference)
            if member.logical_uri is not None:
                if member.logical_uri in logical_uris:
                    raise _invalid_family(
                        "recording_media_delivery_member_uri_conflict"
                    )
                logical_uris.add(member.logical_uri)
            if member.kind == "entry_manifest":
                entry_count += 1
                if member.member_reference != self.entry_member_reference:
                    raise _invalid_family(
                        "recording_media_delivery_entry_manifest_binding_conflict"
                    )
            if member.kind == "segment":
                segment_count += 1

        if entry_count != 1 or self.entry_member_reference not in references:
            raise _invalid_family(
                "recording_media_delivery_entry_manifest_cardinality_invalid"
            )
        if segment_count < 1:
            raise _invalid_family("recording_media_delivery_segment_missing")

    def member_by_reference(self, member_reference: str) -> GovernedMediaOutputMember:
        for member in self.members:
            if member.member_reference == member_reference:
                return member
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_member_not_in_current_family",
        )

    def member_by_logical_uri(self, logical_uri: str) -> GovernedMediaOutputMember:
        for member in self.members:
            if member.logical_uri == logical_uri:
                return member
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_member_not_in_current_family",
        )


@dataclass(frozen=True, slots=True)
class RequestedMediaByteRange:
    """One Media-owned byte range; multi-range delivery is intentionally absent."""

    start: int | None = None
    end_inclusive: int | None = None
    suffix_length: int | None = None

    def resolve(self, total_byte_count: int) -> ResolvedMediaByteRange:
        if total_byte_count <= 0:
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_range_size_unknown",
            )
        if self.suffix_length is not None:
            if (
                self.start is not None
                or self.end_inclusive is not None
                or self.suffix_length <= 0
            ):
                raise _invalid_range()
            length = min(self.suffix_length, total_byte_count)
            return ResolvedMediaByteRange(
                start=total_byte_count - length,
                end_inclusive=total_byte_count - 1,
            )
        if self.start is None or self.start < 0:
            raise _invalid_range()
        if self.start >= total_byte_count:
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_range_unsatisfiable",
            )
        end = self.end_inclusive
        if end is not None and end < self.start:
            raise _invalid_range()
        return ResolvedMediaByteRange(
            start=self.start,
            end_inclusive=(
                total_byte_count - 1 if end is None else min(end, total_byte_count - 1)
            ),
        )


@dataclass(frozen=True, slots=True)
class ResolvedMediaByteRange:
    start: int
    end_inclusive: int

    @property
    def byte_count(self) -> int:
        return self.end_inclusive - self.start + 1


@dataclass(frozen=True, slots=True)
class ProtectedMediaMemberRead:
    """Protected storage result; coordinates remain inside the gateway."""

    body: bytes = field(repr=False)
    stored_byte_count: int
    stored_sha256: str = field(repr=False)
    delivered_sha256: str = field(repr=False)
    range_start: int | None = None
    range_end_inclusive: int | None = None


@dataclass(frozen=True, slots=True)
class GovernedManifestDelivery:
    body: bytes = field(repr=False)
    content_type: str
    member_references: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GovernedMemberDelivery:
    member_reference: str
    kind: MediaOutputMemberKind
    body: bytes = field(repr=False)
    content_type: str
    total_byte_count: int
    delivered_range: ResolvedMediaByteRange | None


@dataclass(frozen=True, slots=True)
class RecordingMediaDeliveryReadinessEvidence:
    """Privacy-safe classifications accepted by the MP.1 evidence profile."""

    outcome: Literal["accepted"] = "accepted"
    policy_version: str = MEDIA_POLICY_VERSION
    playback_profile: str = MEDIA_PLAYBACK_PROFILE
    authorization_result: Literal["accepted"] = "accepted"
    manifest_delivery_result: Literal["accepted"] = "accepted"
    segment_delivery_traversal_result: Literal["accepted"] = "accepted"
    family_membership_result: Literal["accepted"] = "accepted"
    storage_resolution_result: Literal["accepted"] = "accepted"
    byte_integrity_result: Literal["accepted"] = "accepted"
    storage_coordinates_hidden_result: Literal["accepted"] = "accepted"
    fail_closed_result: Literal["enforced"] = "enforced"
    range_readiness_applicability: Literal["not_required"] = (
        RANGE_READINESS_APPLICABILITY
    )
    download_readiness_applicability: Literal["not_required"] = (
        DOWNLOAD_READINESS_APPLICABILITY
    )


class RecordingMediaDeliveryAuthorizer(Protocol):
    async def authorize(self, request: RecordingMediaDeliveryRequest) -> None: ...  # noqa: E704


class RecordingMediaOutputFamilyResolver(Protocol):
    """Metadata-only resolver; implementations must not read object storage."""

    async def resolve_current_family(  # noqa: E704
        self,
        request: RecordingMediaDeliveryRequest,
    ) -> GovernedRecordingMediaOutputFamily: ...  # noqa: E704


class RecordingMediaStorageGateway(Protocol):
    """Storage adapter that resolves private coordinates behind this boundary."""

    async def read_member(  # noqa: E704
        self,
        *,
        media_id: str,
        processing_attempt_id: str,
        output_family_id: str,
        member_reference: str,
        byte_range: ResolvedMediaByteRange | None,
    ) -> ProtectedMediaMemberRead: ...  # noqa: E704


class RecordingMediaDeliveryService:
    """Media-owned governed resolver and protected storage gateway."""

    def __init__(
        self,
        *,
        authorizer: RecordingMediaDeliveryAuthorizer,
        resolver: RecordingMediaOutputFamilyResolver,
        storage_gateway: RecordingMediaStorageGateway,
        member_uri_template: str | None = None,
    ) -> None:
        self._authorizer = authorizer
        self._resolver = resolver
        self._storage_gateway = storage_gateway
        self._member_uri_template = (
            None
            if member_uri_template is None
            else _validated_member_uri_template(member_uri_template)
        )

    async def deliver_entry_manifest(
        self,
        request: RecordingMediaDeliveryRequest,
    ) -> GovernedManifestDelivery:
        family = await self._resolve_authorized_family(request)
        entry = family.member_by_reference(family.entry_member_reference)
        raw = await self._read_member(family=family, member=entry, byte_range=None)
        body, references = _rewrite_manifest(
            family=family,
            manifest_member=entry,
            body=raw.body,
            member_uri_template=self._member_uri_template,
        )
        return GovernedManifestDelivery(
            body=body,
            content_type=entry.content_type,
            member_references=references,
        )

    async def deliver_member(
        self,
        request: RecordingMediaDeliveryRequest,
        *,
        member_reference: str,
        byte_range: RequestedMediaByteRange | None = None,
    ) -> GovernedMemberDelivery:
        family = await self._resolve_authorized_family(request)
        member = family.member_by_reference(member_reference)
        if member.kind == "entry_manifest":
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_entry_requires_manifest_boundary",
            )
        resolved_range = (
            byte_range.resolve(member.byte_count) if byte_range is not None else None
        )
        if member.kind == "media_playlist" and resolved_range is not None:
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_playlist_range_not_supported",
            )
        protected = await self._read_member(
            family=family,
            member=member,
            byte_range=resolved_range,
        )
        delivered_body = protected.body
        if member.kind == "media_playlist":
            delivered_body, _ = _rewrite_manifest(
                family=family,
                manifest_member=member,
                body=protected.body,
                member_uri_template=self._member_uri_template,
            )
        return GovernedMemberDelivery(
            member_reference=member.member_reference,
            kind=member.kind,
            body=delivered_body,
            content_type=member.content_type,
            total_byte_count=member.byte_count,
            delivered_range=resolved_range,
        )

    async def controlled_readiness_probe(
        self,
        request: RecordingMediaDeliveryRequest,
    ) -> RecordingMediaDeliveryReadinessEvidence:
        if request.purpose != "readiness_probe":
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_probe_purpose_required",
            )
        family = await self._resolve_authorized_family(request)
        entry = family.member_by_reference(family.entry_member_reference)
        raw_entry = await self._read_member(
            family=family,
            member=entry,
            byte_range=None,
        )
        _, references = _rewrite_manifest(
            family=family,
            manifest_member=entry,
            body=raw_entry.body,
        )

        visited_playlists = {entry.member_reference}
        pending = [family.member_by_reference(reference) for reference in references]
        while pending:
            member = pending.pop(0)
            if member.kind == "segment":
                await self._read_member(
                    family=family,
                    member=member,
                    byte_range=None,
                )
                return RecordingMediaDeliveryReadinessEvidence()
            if member.kind != "media_playlist":
                raise RecordingMediaDeliveryFailure(
                    "rejected",
                    "recording_media_delivery_manifest_member_type_invalid",
                )
            if member.member_reference in visited_playlists:
                raise RecordingMediaDeliveryFailure(
                    "rejected",
                    "recording_media_delivery_manifest_cycle",
                )
            visited_playlists.add(member.member_reference)
            raw_playlist = await self._read_member(
                family=family,
                member=member,
                byte_range=None,
            )
            _, nested_references = _rewrite_manifest(
                family=family,
                manifest_member=member,
                body=raw_playlist.body,
            )
            pending.extend(
                family.member_by_reference(reference) for reference in nested_references
            )

        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_segment_traversal_missing",
        )

    async def _resolve_authorized_family(
        self,
        request: RecordingMediaDeliveryRequest,
    ) -> GovernedRecordingMediaOutputFamily:
        request.validate()
        # Authorization intentionally precedes resolver and every storage read.
        # The resolver protocol is metadata-only, but this ordering also fails
        # closed if an adapter implementation accidentally grows hidden I/O.
        try:
            await self._authorizer.authorize(request)
        except RecordingMediaDeliveryAdapterFailure as exc:
            raise RecordingMediaDeliveryFailure(
                exc.outcome,
                exc.reason_code,
            ) from exc
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise RecordingMediaDeliveryFailure(
                "retryable",
                "recording_media_delivery_authorization_temporarily_unavailable",
            ) from exc
        except Exception as exc:
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_authorization_result_unknown",
            ) from exc

        try:
            family = await self._resolver.resolve_current_family(request)
        except RecordingMediaDeliveryAdapterFailure as exc:
            raise RecordingMediaDeliveryFailure(
                exc.outcome,
                exc.reason_code,
            ) from exc
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise RecordingMediaDeliveryFailure(
                "retryable",
                "recording_media_delivery_resolution_temporarily_unavailable",
            ) from exc
        except Exception as exc:
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_resolution_result_unknown",
            ) from exc
        family.validate_for(request)
        return family

    async def _read_member(
        self,
        *,
        family: GovernedRecordingMediaOutputFamily,
        member: GovernedMediaOutputMember,
        byte_range: ResolvedMediaByteRange | None,
    ) -> ProtectedMediaMemberRead:
        try:
            protected = await self._storage_gateway.read_member(
                media_id=family.media_id,
                processing_attempt_id=family.processing_attempt_id,
                output_family_id=family.output_family_id,
                member_reference=member.member_reference,
                byte_range=byte_range,
            )
        except RecordingMediaDeliveryAdapterFailure as exc:
            raise RecordingMediaDeliveryFailure(
                exc.outcome,
                exc.reason_code,
            ) from exc
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise RecordingMediaDeliveryFailure(
                "retryable",
                "recording_media_delivery_storage_temporarily_unavailable",
            ) from exc
        except Exception as exc:
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_storage_result_unknown",
            ) from exc
        _validate_protected_read(member, protected, byte_range)
        return protected


def _rewrite_manifest(
    *,
    family: GovernedRecordingMediaOutputFamily,
    manifest_member: GovernedMediaOutputMember,
    body: bytes,
    member_uri_template: str | None = None,
) -> tuple[bytes, tuple[str, ...]]:
    if manifest_member.kind not in {"entry_manifest", "media_playlist"}:
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_member_type_invalid",
        )
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_encoding_invalid",
        ) from exc
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "#EXTM3U" or "\x00" in normalized:
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_syntax_invalid",
        )
    if any(line.strip().upper().startswith("#EXT-X-BYTERANGE") for line in lines):
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_byte_range_playlist_forbidden",
        )

    references: list[str] = []
    referenced_kinds: list[MediaOutputMemberKind] = []
    rewritten: list[str] = []
    previous_nonempty = ""
    for line in lines:
        stripped = line.strip()
        if not stripped:
            rewritten.append(line)
            continue
        if not stripped.startswith("#"):
            member = _manifest_uri_member(
                family,
                manifest_member=manifest_member,
                uri=stripped,
            )
            expected_kind: MediaOutputMemberKind = (
                "media_playlist"
                if previous_nonempty.upper().startswith("#EXT-X-STREAM-INF:")
                else "segment"
            )
            if member.kind != expected_kind:
                raise RecordingMediaDeliveryFailure(
                    "rejected",
                    "recording_media_delivery_manifest_member_type_invalid",
                )
            references.append(member.member_reference)
            referenced_kinds.append(member.kind)
            rewritten.append(
                _emitted_member_uri(member.member_reference, member_uri_template)
            )
            previous_nonempty = stripped
            continue
        if "URI=" not in stripped.upper():
            rewritten.append(line)
            previous_nonempty = stripped
            continue

        matches = list(_URI_ATTRIBUTE_RE.finditer(line))
        uri_attribute_count = len(re.findall(r"\bURI=", line, re.IGNORECASE))
        if not matches or len(matches) != uri_attribute_count:
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_manifest_uri_attribute_invalid",
            )
        if not stripped.upper().startswith(
            ("#EXT-X-MEDIA:", "#EXT-X-I-FRAME-STREAM-INF:")
        ):
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_manifest_uri_attribute_unsupported",
            )

        line_emissions: list[str] = []

        def replace_uri(match: re.Match[str]) -> str:
            member = _manifest_uri_member(
                family,
                manifest_member=manifest_member,
                uri=match.group("uri"),
            )
            if member.kind != "media_playlist":
                raise RecordingMediaDeliveryFailure(
                    "rejected",
                    "recording_media_delivery_manifest_member_type_invalid",
                )
            references.append(member.member_reference)
            referenced_kinds.append(member.kind)
            emitted = _emitted_member_uri(
                member.member_reference, member_uri_template
            )
            line_emissions.append(emitted)
            return f'{match.group("prefix")}"{emitted}"'

        replaced = _URI_ATTRIBUTE_RE.sub(replace_uri, line)
        # Belt-and-braces against a silent substitution miss, keyed to the
        # actually emitted form rather than to one fixed scheme.
        if "URI=" in replaced.upper() and any(
            emitted not in replaced for emitted in line_emissions
        ):
            raise RecordingMediaDeliveryFailure(
                "rejected",
                "recording_media_delivery_manifest_uri_attribute_invalid",
            )
        rewritten.append(replaced)
        previous_nonempty = stripped

    if not references:
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_members_missing",
        )
    if "segment" in referenced_kinds and not any(
        line.strip().upper() == "#EXT-X-ENDLIST" for line in lines
    ):
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_terminal_end_missing",
        )
    return "\n".join(rewritten).encode("utf-8"), tuple(references)


def _manifest_uri_member(
    family: GovernedRecordingMediaOutputFamily,
    *,
    manifest_member: GovernedMediaOutputMember,
    uri: str,
) -> GovernedMediaOutputMember:
    if not _is_safe_relative_member_uri(uri):
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_uri_forbidden",
        )
    base = (
        PurePosixPath(manifest_member.logical_uri).parent
        if manifest_member.logical_uri is not None
        else PurePosixPath()
    )
    family_logical_uri = str(base / PurePosixPath(uri))
    member = family.member_by_logical_uri(family_logical_uri)
    if manifest_member.kind == "media_playlist" and member.kind != "segment":
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_manifest_member_type_invalid",
        )
    return member


def _validate_protected_read(
    member: GovernedMediaOutputMember,
    protected: ProtectedMediaMemberRead,
    byte_range: ResolvedMediaByteRange | None,
) -> None:
    if (
        protected.stored_byte_count != member.byte_count
        or protected.stored_sha256.lower() != member.sha256_digest.lower()
        or not _is_sha256(protected.delivered_sha256)
    ):
        raise RecordingMediaDeliveryFailure(
            "reconciliation_required",
            "recording_media_delivery_stored_integrity_conflict",
        )
    delivered_digest = hashlib.sha256(protected.body).hexdigest()
    if delivered_digest != protected.delivered_sha256.lower():
        raise RecordingMediaDeliveryFailure(
            "reconciliation_required",
            "recording_media_delivery_delivered_integrity_conflict",
        )
    if byte_range is None:
        if (
            protected.range_start is not None
            or protected.range_end_inclusive is not None
            or len(protected.body) != member.byte_count
            or delivered_digest != member.sha256_digest.lower()
        ):
            raise RecordingMediaDeliveryFailure(
                "reconciliation_required",
                "recording_media_delivery_complete_read_conflict",
            )
        return
    if (
        protected.range_start != byte_range.start
        or protected.range_end_inclusive != byte_range.end_inclusive
        or len(protected.body) != byte_range.byte_count
    ):
        raise RecordingMediaDeliveryFailure(
            "reconciliation_required",
            "recording_media_delivery_range_response_conflict",
        )


def _is_safe_opaque_identifier(value: str) -> bool:
    candidate = str(value or "")
    return bool(
        candidate
        and len(candidate) <= 256
        and not any(character.isspace() for character in candidate)
        and not any(marker in candidate for marker in ("/", "\\", "?", "#", "%"))
        and candidate not in {".", ".."}
    )


def _is_safe_relative_member_uri(value: str | None) -> bool:
    if value is None:
        return False
    candidate = str(value)
    if (
        not candidate
        or len(candidate) > 512
        or candidate != candidate.strip()
        or "\\" in candidate
        or "%" in candidate
        or "?" in candidate
        or "#" in candidate
        or any(character.isspace() for character in candidate)
    ):
        return False
    parsed = urlsplit(candidate)
    if parsed.scheme or parsed.netloc or candidate.startswith("/"):
        return False
    parts = PurePosixPath(candidate).parts
    return bool(parts) and all(part not in {"", ".", ".."} for part in parts)


def _is_sha256(value: str) -> bool:
    candidate = str(value or "").lower()
    return len(candidate) == 64 and all(
        character in "0123456789abcdef" for character in candidate
    )


def _opaque_member_uri(member_reference: str) -> str:
    return f"{_OPAQUE_MEMBER_URI_PREFIX}{member_reference}"


def _emitted_member_uri(
    member_reference: str, member_uri_template: str | None
) -> str:
    if member_uri_template is None:
        return _opaque_member_uri(member_reference)
    return member_uri_template.replace(MEMBER_URI_TEMPLATE_TOKEN, member_reference)


def _validated_member_uri_template(value: str) -> str:
    """Caller-owned opaque input, hygiene-checked and never interpreted.

    Relative only: no scheme, no host, no leading slash — a template that
    could name a fetchable coordinate is refused at construction. Exactly one
    placeholder token, and nothing a manifest line cannot carry.
    """

    candidate = str(value)
    parsed = urlsplit(candidate)
    if (
        not candidate
        or len(candidate) > 512
        or candidate.count(MEMBER_URI_TEMPLATE_TOKEN) != 1
        or parsed.scheme
        or parsed.netloc
        or candidate.startswith("/")
        or "\\" in candidate
        or any(character.isspace() for character in candidate)
        or any(ord(character) < 32 or ord(character) == 127 for character in candidate)
    ):
        raise RecordingMediaDeliveryFailure(
            "rejected",
            "recording_media_delivery_member_uri_template_invalid",
        )
    return candidate


def _invalid_family(reason_code: str) -> RecordingMediaDeliveryFailure:
    return RecordingMediaDeliveryFailure("rejected", reason_code)


def _invalid_range() -> RecordingMediaDeliveryFailure:
    return RecordingMediaDeliveryFailure(
        "rejected",
        "recording_media_delivery_range_invalid",
    )


__all__ = [
    "DOWNLOAD_READINESS_APPLICABILITY",
    "GovernedManifestDelivery",
    "GovernedMediaOutputMember",
    "GovernedMemberDelivery",
    "GovernedRecordingMediaOutputFamily",
    "MEDIA_PLAYBACK_PROFILE",
    "MEDIA_POLICY_VERSION",
    "MEMBER_URI_TEMPLATE_TOKEN",
    "ProtectedMediaMemberRead",
    "RANGE_READINESS_APPLICABILITY",
    "RecordingMediaDeliveryAdapterFailure",
    "RecordingMediaDeliveryAuthorizer",
    "RecordingMediaDeliveryFailure",
    "RecordingMediaDeliveryReadinessEvidence",
    "RecordingMediaDeliveryRequest",
    "RecordingMediaDeliveryService",
    "RecordingMediaOutputFamilyResolver",
    "RecordingMediaStorageGateway",
    "RequestedMediaByteRange",
    "ResolvedMediaByteRange",
]

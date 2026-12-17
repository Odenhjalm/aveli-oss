
import hashlib
import re
from uuid import UUID

from ..repositories import pro as repo

STATEMENT_PATTERN = re.compile(
    r"^PRO-REVIEW-AUTHORITY (?P<statement_id>[0-9a-f-]{36}) owner=person:owner decided=(?P<decided>\d{4}-\d{2}-\d{2}) "
    r"recipient=(?P<recipient>[0-9a-f-]{36}) scope=pro_review action=(?P<action>grant|revoke) "
    r"expected_previous=(?P<previous>[0-9a-f-]{36}|null)$"
)


class AuthorityRefused(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def find_statement(document, statement_id):
    """The exact ID-marked statement line, without its line ending (KD3)."""
    matches = [line for line in document.decode("utf-8").split("\n")
               if line.rstrip("\r").startswith("PRO-REVIEW-AUTHORITY " + statement_id + " ")]
    if len(matches) != 1:
        raise AuthorityRefused("statement_missing_or_ambiguous")
    return matches[0].rstrip("\r")


def parse_statement(line):
    m = STATEMENT_PATTERN.match(line)
    if not m:
        raise AuthorityRefused("statement_malformed")
    return {"statement_id": str(UUID(m["statement_id"])), "decided": m["decided"],
            "recipient": str(UUID(m["recipient"])), "action": m["action"],
            "previous": None if m["previous"] == "null" else str(UUID(m["previous"]))}


def verify_event(row):
    """Recompute every hash and the statement binding of one stored event; False on any drift."""
    try:
        document = bytes(row["decision_document_bytes"])
        if sha256(document) != row["document_sha256"]:
            return False
        line = find_statement(document, str(row["statement_id"]))
        if sha256(line.encode("utf-8")) != row["statement_sha256"]:
            return False
        parsed = parse_statement(line)
        return (parsed["recipient"] == str(row["recipient_id"]) and parsed["action"] == row["action"]
                and parsed["previous"] == (str(row["previous_event_id"]) if row["previous_event_id"] else None)
                and row["decision_owner"] == "person:owner" and re.fullmatch(r"[0-9a-f]{40}", row["source_commit"] or "") is not None)
    except (AuthorityRefused, UnicodeDecodeError, ValueError, TypeError):
        return False


async def current_grant(conn, recipient_id):
    """The verified chain end when it is a grant; None for missing, revoked or unreadable chains.

    The chain is walked by ``previous_event_id`` from the root (one root per recipient,
    one successor per event), never by timestamps.
    """
    rows = await repo.authority_chain(conn, str(recipient_id))
    if not rows:
        return None
    by_previous = {}
    root = None
    for row in rows:
        key = str(row["previous_event_id"]) if row["previous_event_id"] else None
        if key in by_previous:
            return None
        by_previous[key] = row
    root = by_previous.get(None)
    if root is None:
        return None
    end, seen = root, 0
    while True:
        if not verify_event(end):
            return None
        seen += 1
        following = by_previous.get(str(end["id"]))
        if following is None:
            break
        end = following
    if seen != len(rows):
        return None
    return end if end["action"] == "grant" else None


def verify_decision_ref(decision_ref, document):
    """The reference's hashes against the supplied document bytes; returns the parsed statement."""
    for key in ("path", "commit", "document_sha256", "statement_id", "statement_sha256"):
        if not isinstance(decision_ref.get(key), str) or not decision_ref[key]:
            raise AuthorityRefused("decision_ref_incomplete")
    if not re.fullmatch(r"[0-9a-f]{40}", decision_ref["commit"]):
        raise AuthorityRefused("commit_malformed")
    if sha256(document) != decision_ref["document_sha256"]:
        raise AuthorityRefused("document_hash_mismatch")
    line = find_statement(document, decision_ref["statement_id"])
    if sha256(line.encode("utf-8")) != decision_ref["statement_sha256"]:
        raise AuthorityRefused("statement_hash_mismatch")
    return parse_statement(line)


async def register(conn, *, registrar_id, recipient_id, action, decision_ref, document, command_id,
                   registration_proof_ref, signing_key=None):
    registrar_id, recipient_id, command_id = str(registrar_id), str(recipient_id), str(UUID(str(command_id)))
    registration_proof_ref = str(UUID(str(registration_proof_ref)))
    statement = verify_decision_ref(decision_ref, document)
    if statement["recipient"] != recipient_id or statement["action"] != action:
        raise AuthorityRefused("statement_binds_other_recipient_or_action")
    await repo.lock(conn, [recipient_id, registrar_id])
    prior = await repo.command(conn, registrar_id, command_id)
    from . import pro_command_binding as binding_keys
    from ..config import settings

    key = binding_keys.derive_key(settings.jwt_secret if signing_key is None else signing_key)
    content = {"recipient": recipient_id, "action": action, "decision_ref": decision_ref}
    binding = binding_keys.bind(key, "authority", content)
    if prior:
        if prior["operation"] != "authority" or not binding_keys.matches(
                prior["hmac_key_id"], prior["request_hmac"], key, "authority", content):
            raise AuthorityRefused("command_conflict")
        row = await repo.one(conn, "select * from app.pro_review_authority_events where id=%s", (prior["result_ref"],))
        return row, False
    if await repo.statement_consumed(conn, statement["statement_id"]):
        raise AuthorityRefused("statement_already_consumed")
    end = await repo.authority_end(conn, recipient_id)
    end_id = str(end["id"]) if end else None
    if statement["previous"] != end_id:
        raise AuthorityRefused("expected_previous_not_chain_end")
    if end is not None and not verify_event(end):
        raise AuthorityRefused("chain_end_unverifiable")
    if action == "revoke" and (end is None or end["action"] != "grant"):
        raise AuthorityRefused("nothing_to_revoke")
    if action == "grant" and end is not None and end["action"] == "grant":
        raise AuthorityRefused("grant_already_current")
    row = await repo.insert_authority_event(
        conn, recipient_id=recipient_id, action=action, previous_event_id=end_id, statement_id=statement["statement_id"],
        decision_document_ref=decision_ref["path"], decision_document_bytes=document,
        document_sha256=decision_ref["document_sha256"], statement_sha256=decision_ref["statement_sha256"],
        source_commit=decision_ref["commit"], signed_expected_previous=end_id,
        registration_proof_ref=registration_proof_ref, registered_by=registrar_id)
    await repo.record_command(conn, command_id, registrar_id, "authority", binding, binding_keys.key_id(key), row["id"])
    return row, True

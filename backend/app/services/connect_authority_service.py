
import hashlib
import re
from uuid import UUID

from ..repositories import connect as repo

STATEMENT_PATTERN = re.compile(
    r"^CONNECT-ACCOUNT-AUTHORITY (?P<statement_id>[0-9a-f-]{36}) owner=person:owner decided=(?P<decided>\d{4}-\d{2}-\d{2}) "
    r"recipient=(?P<recipient>[0-9a-f-]{36}) scope=connect_account_decision action=(?P<action>grant|revoke) "
    r"expected_previous=(?P<previous>[0-9a-f-]{36}|null)$"
)
DECISION_REF_PATTERN = re.compile(
    r"^(?P<path>[^@\s]+)@(?P<commit>[0-9a-f]{40})#(?P<statement_id>[0-9a-f-]{36}) "
    r"doc=(?P<document_sha256>[0-9a-f]{64}) stmt=(?P<statement_sha256>[0-9a-f]{64}) "
    r"recipient=(?P<recipient>[0-9a-f-]{36}) action=(?P<action>grant|revoke) expected_previous=(?P<previous>[0-9a-f-]{36}|null)$"
)


class AuthorityRefused(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def find_statement(document, statement_id):
    matches = [line for line in document.decode("utf-8").split("\n")
               if line.rstrip("\r").startswith("CONNECT-ACCOUNT-AUTHORITY " + statement_id + " ")]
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


def decision_ref_text(decision_ref, statement):
    return (f"{decision_ref['path']}@{decision_ref['commit']}#{statement['statement_id']} "
            f"doc={decision_ref['document_sha256']} stmt={decision_ref['statement_sha256']} "
            f"recipient={statement['recipient']} action={statement['action']} "
            f"expected_previous={statement['previous'] or 'null'}")


def verify_event(row):
    """The stored reference's structure and its binding to the row; False on any drift."""
    m = DECISION_REF_PATTERN.match(str(row.get("decision_ref") or ""))
    if not m:
        return False
    previous = str(row["previous_event_id"]) if row.get("previous_event_id") else None
    return (m["recipient"] == str(row["recipient_id"]) and m["action"] == row["action"]
            and (None if m["previous"] == "null" else m["previous"]) == previous
            and row.get("decision_owner") == "person:owner")


async def current_grant(conn, recipient_id):
    """The verified chain end when it is a grant; None for missing, revoked or unreadable chains."""
    rows = await repo.authority_chain(conn, str(recipient_id))
    if not rows:
        return None
    by_previous = {}
    for row in rows:
        key = str(row["previous_event_id"]) if row["previous_event_id"] else None
        if key in by_previous:
            return None
        by_previous[key] = row
    end = by_previous.get(None)
    if end is None:
        return None
    seen = 0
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


async def register(conn, *, registrar_id, recipient_id, action, decision_ref, document):
    registrar_id, recipient_id = str(registrar_id), str(recipient_id)
    statement = verify_decision_ref(decision_ref, document)
    if statement["recipient"] != recipient_id or statement["action"] != action:
        raise AuthorityRefused("statement_binds_other_recipient_or_action")
    await repo.lock(conn, [recipient_id, registrar_id])
    text = decision_ref_text(decision_ref, statement)
    prior = await repo.authority_event_by_decision_ref(conn, text)
    if prior is not None:
        return prior, False
    for row in await repo.authority_chain(conn, recipient_id):
        if ("#" + statement["statement_id"] + " ") in str(row["decision_ref"]):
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
    row = await repo.insert_authority_event(conn, recipient_id=recipient_id, action=action, previous_event_id=end_id,
                                            decision_ref=text, registered_by=registrar_id)
    return row, True

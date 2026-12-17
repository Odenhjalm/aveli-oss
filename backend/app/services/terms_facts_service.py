import hashlib
from uuid import UUID

from ..repositories import pro as repo

KINDS = {"seller": "dpp_seller_terms_versions", "buyer": "dpp_buyer_terms_versions"}
STATUSES = ("private_person", "trader")
TRADER_FIELDS = ("name", "org_no", "address", "email", "phone")


class TermsError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def current_version(conn, kind: str, at=None) -> dict | None:
    """The version in force at ``at`` (default now), its text and hash; ``None`` when no version is in force."""
    table = KINDS[kind]
    row = await repo.one(
        conn,
        f"select version_ref,document_sha256,full_text,receipt_ref,valid_from from app.{table} "
        "where valid_from <= coalesce(%s, clock_timestamp()) order by valid_from desc, version_ref desc limit 1",
        (at,),
    )
    if row is None:
        return None
    raw = bytes(row["full_text"])
    if hashlib.sha256(raw).hexdigest() != row["document_sha256"]:
        raise TermsError("terms_integrity_fault")
    return {"version_ref": row["version_ref"], "document_sha256": row["document_sha256"], "text": raw.decode("utf-8"),
            "receipt_ref": row["receipt_ref"], "valid_from": row["valid_from"]}


def _identity(status: str, identity):
    if status not in STATUSES:
        raise TermsError("seller_status_invalid")
    if status == "private_person":
        if identity:
            raise TermsError("trader_identity_not_allowed")
        return None
    if not isinstance(identity, dict) or any(not str(identity.get(k) or "").strip() for k in TRADER_FIELDS):
        raise TermsError("trader_identity_incomplete")
    return {k: str(identity[k]).strip() for k in TRADER_FIELDS}


async def accept_seller_terms(conn, seller, *, mode: str, version_ref: str, document_sha256: str, status: str,
                              identity=None, command_id) -> dict:
    """Record the seller's acceptance of the version in force. A replayed command returns its first result."""
    from psycopg.types.json import Jsonb

    seller, command_id = str(seller), str(UUID(str(command_id)))
    if mode not in ("test", "live"):
        raise TermsError("mode_invalid")
    prior = await repo.one(conn, "select * from app.dpp_seller_terms_acceptances where command_id=%s", (command_id,))
    if prior is not None:
        if str(prior["seller"]) != seller:
            raise TermsError("command_conflict")
        return prior
    trader = _identity(status, identity)
    version = await current_version(conn, "seller")
    if version is None:
        raise TermsError("seller_terms_unavailable")
    if (version_ref, document_sha256) != (version["version_ref"], version["document_sha256"]):
        raise TermsError("terms_version_stale")
    await repo.lock(conn, [seller])
    return await repo.one(
        conn,
        "insert into app.dpp_seller_terms_acceptances(mode,seller,version_ref,document_sha256,status_declaration,trader_identity,command_id) "
        "values(%s,%s,%s,%s,%s,%s,%s) returning *",
        (mode, seller, version_ref, document_sha256, status, Jsonb(trader) if trader else None, command_id),
    )


async def seller_terms_term(conn, seller, mode: str, at=None) -> tuple[str, dict | None]:
    version = await current_version(conn, "seller", at)
    if version is None:
        return "unavailable", None
    latest = await repo.one(
        conn,
        "select * from app.dpp_seller_terms_acceptances where seller=%s and mode=%s and accepted_at <= coalesce(%s, clock_timestamp()) "
        "order by accepted_at desc, id desc limit 1",
        (str(seller), mode, at),
    )
    if latest is None or (latest["version_ref"], latest["document_sha256"]) != (version["version_ref"], version["document_sha256"]):
        return "not_accepted", None
    return "accepted", latest


async def terms_refs_reader(conn, seller) -> tuple[str, str]:
    state, acceptance = await seller_terms_term(conn, seller, "test")
    if state != "accepted":
        raise TermsError("seller_terms_" + state)
    return str(acceptance["id"]), str(acceptance["id"])


async def accept_buyer_terms(conn, buyer, reservation_id, *, version_ref: str, document_sha256: str, command_id) -> dict:
    """Bind the buyer terms in force to one reservation. A second acceptance for the same reservation is refused."""
    buyer, reservation_id, command_id = str(buyer), str(reservation_id), str(UUID(str(command_id)))
    prior = await repo.one(conn, "select * from app.dpp_buyer_terms_acceptances where reservation_id=%s", (reservation_id,))
    if prior is not None:
        if str(prior["command_id"]) == command_id and str(prior["buyer"]) == buyer:
            return prior
        raise TermsError("buyer_terms_already_bound")
    version = await current_version(conn, "buyer")
    if version is None:
        raise TermsError("buyer_terms_unavailable")
    if (version_ref, document_sha256) != (version["version_ref"], version["document_sha256"]):
        raise TermsError("terms_version_stale")
    owner = await repo.one(conn, "select recipient_subject_id from app.dpp_reservations where id=%s", (reservation_id,))
    if owner is None or str(owner["recipient_subject_id"]) != buyer:
        raise TermsError("not_found")
    return await repo.one(
        conn,
        "insert into app.dpp_buyer_terms_acceptances(reservation_id,buyer,version_ref,document_sha256,command_id) "
        "values(%s,%s,%s,%s,%s) returning *",
        (reservation_id, buyer, version_ref, document_sha256, command_id),
    )

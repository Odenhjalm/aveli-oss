"""Internal KU90 backend. Actor always comes from the application's authenticated session."""

import base64
import json
import os
from datetime import date, datetime, timezone
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .annual import FIELDS, annual_xml, validate_xml

from .retention import erase, sweep_records

ZERO = UUID(int=0)


def json_bytes(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


class Register:
    def __init__(self, conn, key, *, schema, clock=lambda: datetime.now(timezone.utc)):
        self.schema = schema
        self.db, self.cipher, self.clock = conn, AESGCM(key), clock

    def encrypt(self, payload, context):
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, payload, context.encode())

    def decrypt(self, body, context):
        return self.cipher.decrypt(body[:12], body[12:], context.encode())

    def lock_year(self, year):
        self.db.execute("select pg_advisory_xact_lock(%s,%s)", (2371, year))

    def audit(self, actor, year, ref, operation):
        self.db.execute(
            "insert into ku90.audit values (%s,%s,%s,%s,%s)",
            (actor, year, ref, operation, self.clock()),
        )

    def authorize(self, actor, year, duty, subject=None):
        row = self.db.execute(
            "select 1 from ku90.current_mandate where actor=%s and period=%s and duty=%s and subject=%s",
            (actor, year, duty, subject or actor),
        ).fetchone()
        if not row:
            raise PermissionError("KU90 access denied")

    def store(self, year, subject, kind, value, *, fiscal_end=None, ref=None):
        ref = ref or uuid4()
        until = date(max(year, fiscal_end or year) + 8, 1, 1)
        encrypted = self.encrypt(json_bytes(value), f"{year}/{subject}/{kind}/{ref}")
        self.db.execute(
            "insert into ku90.record(id,period,subject,kind,saved_at,delete_on,body) values (%s,%s,%s,%s,%s,%s,%s)",
            (ref, year, subject, kind, self.clock(), until, encrypted),
        )
        return ref

    def rows(self, year, kind, subject=None):
        sql = "select id,subject,body from ku90.record where period=%s and kind=%s"
        args = [year, kind]
        if subject is not None:
            sql += " and subject=%s"
            args.append(subject)
        return [
            (ref, owner, json.loads(self.decrypt(body, f"{year}/{owner}/{kind}/{ref}")))
            for ref, owner, body in self.db.execute(sql + " order by seq", args)
        ]

    def submit(self, actor, year, subject, form, values):
        with self.db.transaction():
            self.lock_year(year)
            self.authorize(actor, year, "seller", subject)
            if (
                form not in ("person", "company")
                or not values
                or values.keys() - FIELDS["seller"].keys()
            ):
                raise ValueError("invalid seller fields")
            if any(not isinstance(v, str) or not v.strip() for v in values.values()):
                raise ValueError("empty seller value")
            for previous, _, _ in self.rows(year, "pending", subject):
                self.remove(previous)
            ref = self.store(year, subject, "pending", {"form": form, "values": values})
            self.audit(actor, year, ref, "submit")
            return ref

    def check_sources(self, year, subject, checks):
        sources = set()
        for check in checks.values():
            if set(check) != {"source", "method"} or not check["method"].strip():
                raise ValueError("missing verification method")
            sources.add(UUID(str(check["source"])))
        found = self.db.execute(
            "select id from ku90.record where period=%s and subject=%s and kind='evidence' and id=any(%s) for share",
            (year, subject, list(sources)),
        )
        if sources != {row[0] for row in found}:
            raise ValueError("missing source for this subject and period")

    def verify(self, actor, year, subject, pending, checks, *, omitted):
        with self.db.transaction():
            self.lock_year(year)
            self.authorize(actor, year, "reporter")
            drafts = dict((r, v) for r, _, v in self.rows(year, "pending", subject))
            draft = drafts.get(pending)
            if not draft:
                raise ValueError("submission unavailable")
            values = draft["values"]
            required = {
                "Inkomsttagare",
                "Postort",
                "LandskodPostort",
                "LandskodHemvist1Saljare",
            }
            required |= (
                {"Fornamn", "Efternamn", "FodelsedatumSaljare"}
                if draft["form"] == "person"
                else {"OrgNamn"}
            )
            if not required <= values.keys() or not (
                {"TIN", "TINSaljareSaknas"} & values.keys()
            ):
                raise ValueError("required evidence missing")
            if ("TIN" in values) == ("TINSaljareSaknas" in values):
                raise ValueError("ambiguous tax evidence")
            for left, right in [
                ("TIN", "LandskodTIN"),
                ("KontonummerSaljare", "TypAvKontonummerSaljare"),
                *((f"TIN{i}Saljare", f"LandskodTIN{i}Saljare") for i in (2, 3, 4)),
            ]:
                if (left in values) != (right in values):
                    raise ValueError("incomplete field pair")
            if set(checks) != set(values):
                raise ValueError("missing field checks")
            if not any(values.get(k) for k in ("Gatuadress", "FriAdress", "Postbox")):
                raise ValueError("address evidence missing")
            if (
                draft["form"] == "company"
                and {"Fornamn", "Efternamn", "FodelsedatumSaljare"} & values.keys()
            ):
                raise ValueError("individual fields on company")
            if draft["form"] == "person" and "OrgNamn" in values:
                raise ValueError("company identity on individual")
            if set(omitted) != FIELDS["seller"].keys() - values.keys() or any(
                not reason.strip() for reason in omitted.values()
            ):
                raise ValueError("missing applicability assessment")
            self.check_sources(year, subject, checks)
            verified = dict(
                draft,
                checks=checks,
                omitted=omitted,
                by=str(actor),
                at=self.clock().isoformat(),
                period=year,
            )
            ref = self.store(year, subject, "verified", verified)
            self.remove(pending)
            self.audit(actor, year, ref, "verify")
            return ref

    def pending(self, actor, year, subject):
        with self.db.transaction():
            self.authorize(actor, year, "reporter")
            rows = self.rows(year, "pending", subject)
            if not rows:
                raise LookupError("submission unavailable")
            ref, _, draft = rows[-1]
            self.audit(actor, year, ref, "pending_read")
            return {"reference": str(ref), **draft}

    def read(self, actor, year, subject, *, own=False):
        with self.db.transaction():
            self.authorize(
                actor, year, "seller" if own else "reporter", subject if own else None
            )
            rows = self.rows(year, "verified", subject)
            if not rows:
                raise LookupError("verified record unavailable")
            ref, _, record = rows[-1]
            self.audit(actor, year, ref, "self_read" if own else "report_read")
            if own:
                return {
                    k: v
                    for k, v in record["values"].items()
                    if k
                    not in (
                        "KontoinnehavarensNamnSaljare",
                        "AnnanFinansiellInfoSaljare",
                    )
                }
            return record

    def finance(
        self,
        actor,
        year,
        subject,
        booking,
        quarter,
        earnings,
        count,
        fee,
        tax,
        source,
        *,
        fiscal_end,
        event,
    ):
        with self.db.transaction():
            self.lock_year(year)
            self.authorize(actor, year, "finance")
            if (
                quarter not in range(1, 5)
                or fiscal_end < year
                or any(type(v) is not int for v in (earnings, count, fee, tax))
            ):
                raise ValueError("invalid reconciliation entry")
            if not self.db.execute(
                "update ku90.record set delete_on=greatest(delete_on,%s) where id=%s and period=%s and subject=%s and kind='evidence' returning id",
                (date(fiscal_end + 8, 1, 1), source, year, subject),
            ).fetchone():
                raise ValueError("missing financial evidence")
            value = dict(
                booking=str(UUID(str(booking))),
                quarter=quarter,
                earnings=earnings,
                count=count,
                fee=fee,
                tax=tax,
                source=str(UUID(str(source))),
                currency="SEK",
                activity="personal_service",
            )
            self.store(year, subject, "ledger", value, fiscal_end=fiscal_end, ref=event)
            self.audit(actor, year, event, "ledger")

    def quarter_exercise(self, actor, year):
        with self.db.transaction():
            self.authorize(actor, year, "finance")
            self.audit(actor, year, ZERO, "quarter_exercise_read")
            return (
                [value for _, _, value in self.rows(year, "synthetic_booking")],
                [value for _, _, value in self.rows(year, "synthetic_account")],
            )

    def quarters(self, actor, year):
        with self.db.transaction():
            self.authorize(actor, year, "finance")
            self.audit(actor, year, ZERO, "quarter_read")
            return [
                dict(value, subject=str(subject), event=str(ref))
                for ref, subject, value in self.rows(year, "ledger")
            ]

    def export(self, actor, year):
        with self.db.transaction():
            self.lock_year(year)
            self.authorize(actor, year, "reporter")
            platform = self.rows(year, "platform", ZERO)
            if not platform:
                raise ValueError("platform evidence missing")
            ledger = {}
            evidence = {"platform": str(platform[-1][0]), "ledger": [], "sellers": {}}
            for event, subject, entry in self.rows(year, "ledger"):
                evidence["ledger"].append(str(event))
                ledger.setdefault(subject, []).append(entry)
            reports = [
                (self.read(actor, year, s), entries) for s, entries in ledger.items()
            ]
            # An unreviewed change must be resolved before a new snapshot is issued.
            if any(self.rows(year, "pending", s) for s in ledger):
                raise ValueError("seller review pending")
            evidence["sellers"] = {
                str(s): str(self.rows(year, "verified", s)[-1][0]) for s in ledger
            }
            xml = annual_xml(year, platform[-1][2], reports, self.clock())
            validate_xml(xml, self.schema)
            ref = self.store(
                year,
                ZERO,
                "annual",
                {"data": base64.b64encode(xml).decode(), "sources": evidence},
            )
            self.audit(actor, year, ref, "export")
            return ref, xml

    def remove(self, ref):
        erase(self.db, ref, self.clock())

    def platform(self, actor, year, profile, checks):
        """Verify the operator/contact profile before using it for an annual return."""
        with self.db.transaction():
            self.lock_year(year)
            self.authorize(actor, year, "reporter")
            required = {
                "sender_id",
                "technical_contact",
                "contact",
                "operator",
                "platform",
            }
            if set(profile) != required or not profile["sender_id"]:
                raise ValueError("invalid sender")
            for key in ("technical_contact", "contact"):
                if not {"Namn", "Telefon", "Epostadress"} <= profile[key].keys():
                    raise ValueError("missing contact")
            if (
                not {
                    "UppgiftslamnarId",
                    "NamnUppgiftslamnare",
                    "PostortUGL",
                    "LandskodPostortUGL",
                }
                <= profile["operator"].keys()
            ):
                raise ValueError("missing operator fields")
            if (
                not {"PlattformsNamn1", "AnknytningTillSverigeUGL"}
                <= profile["platform"].keys()
            ):
                raise ValueError("missing platform fields")
            if set(profile["operator"]) - FIELDS["operator"].keys() or set(
                profile["platform"]
            ) - {
                "AnknytningTillSverigeUGL",
                *(f"PlattformsNamn{i}" for i in range(1, 5)),
            }:
                raise ValueError("invalid platform field")
            paths = {
                f"{k}.{n}" for k, v in profile.items() if isinstance(v, dict) for n in v
            } | {"sender_id"}
            if set(checks) != paths or any(
                not c["method"].strip() for c in checks.values()
            ):
                raise ValueError("missing platform checks")
            self.check_sources(year, ZERO, checks)
            ref = self.store(
                year,
                ZERO,
                "platform",
                dict(
                    profile, checks=checks, by=str(actor), at=self.clock().isoformat()
                ),
            )
            self.audit(actor, year, ref, "verify_platform")

    def document(self, actor, year, subject, category, content, parent=None):
        with self.db.transaction():
            self.authorize(actor, year, "reporter")
            if category not in {"evidence", "receipt", "seller_notice", "correction"}:
                raise ValueError("document category")
            if category != "evidence":
                if not self.db.execute(
                    "select 1 from ku90.record where id=%s and period=%s and kind='annual'",
                    (parent, year),
                ).fetchone():
                    raise ValueError("missing annual original")
            ref = self.store(
                year,
                subject,
                category,
                {
                    "data": base64.b64encode(content).decode(),
                    "parent": str(parent) if parent else None,
                },
            )
            self.audit(actor, year, ref, "archive")
            return ref

    def archived(self, actor, year, ref, *, own_notice=False, subject=None):
        with self.db.transaction():
            if own_notice and subject is None:
                raise PermissionError("seller required")
            self.authorize(
                actor,
                year,
                "seller" if own_notice else "reporter",
                subject if own_notice else None,
            )
            row = self.db.execute(
                "select subject,kind,body from ku90.record where period=%s and id=%s",
                (year, ref),
            ).fetchone()
            if not row or row[1] not in {
                "evidence",
                "receipt",
                "seller_notice",
                "correction",
                "annual",
            }:
                raise LookupError("document unavailable")
            owner, kind, body = row
            if own_notice and (owner != subject or kind != "seller_notice"):
                raise PermissionError("document unavailable")
            value = json.loads(self.decrypt(body, f"{year}/{owner}/{kind}/{ref}"))
            self.audit(actor, year, ref, "document_read")
            return base64.b64decode(value["data"])

    def backup(self):
        # Data only: current mandates and erasure journal are authoritative outside snapshots.
        with self.db.transaction():
            ref = uuid4()
            records = self.db.execute(
                "select id,period,subject,kind,saved_at,delete_on,body,seq from ku90.record order by seq"
            )
            rows = [
                [
                    str(i),
                    y,
                    str(s),
                    k,
                    t.isoformat(),
                    d.isoformat(),
                    base64.b64encode(b).decode(),
                    seq,
                ]
                for i, y, s, k, t, d, b, seq in records
            ]
            self.db.execute(
                "insert into ku90.backup values (%s,%s,%s)",
                (ref, self.clock(), self.encrypt(json_bytes(rows), f"backup/{ref}")),
            )
            return ref

    def sweep(self):
        # Restore must run this unconditionally, even after today's scheduled run.
        return sweep_records(self.db, self.clock())

    def restore(self, ref):
        with self.db.transaction():
            self.db.execute(
                "lock table ku90.record,ku90.erasure,ku90.backup in exclusive mode"
            )
            self.sweep()
            row = self.db.execute(
                "select body from ku90.backup where id=%s", (ref,)
            ).fetchone()
            if not row:
                raise LookupError("backup unavailable")
            for i, y, s, k, t, d, b, seq in json.loads(
                self.decrypt(row[0], f"backup/{ref}")
            ):
                self.db.execute(
                    """insert into ku90.record(id,period,subject,kind,saved_at,delete_on,body,seq) overriding system value
                    select %s,%s,%s,%s,%s,%s,%s,%s where not exists(select from ku90.erasure where id=%s)
                    on conflict(id) do nothing""",
                    (i, y, s, k, t, d, base64.b64decode(b), seq, i),
                )
            self.db.execute(
                "select setval(pg_get_serial_sequence('ku90.record','seq'),greatest(coalesce(max(seq),1),(select last_value from ku90.record_seq_seq))) from ku90.record"
            )
            self.sweep()

    def tax_status(self, year, subject):
        """Internal projection for the payment backend only. Never returns a TIN."""
        status = {"value": "unknown", "observed_at": self.clock(), "source_ref": None}
        if self.rows(year, "pending", subject):
            return status
        rows = self.rows(year, "verified", subject)
        if rows:
            ref, _, record = rows[-1]
            if record["values"].get("TIN") and record["checks"].get("TIN"):
                status.update(
                    value="verified",
                    observed_at=datetime.fromisoformat(record["at"]),
                    source_ref=str(ref),
                )
        return status

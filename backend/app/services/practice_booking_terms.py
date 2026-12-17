"""Published versions, immutable originals and the recipient's booking receipt."""

from dataclasses import dataclass
import hashlib
from pathlib import Path

from . import swedish_time


VERSION_ID = "DPP-MV-0.1"
SHA256 = "ed966547d2406fc93c1f0e0e7c123953480fb7f9212a1d1227eafb0d3d89ce9a"
CURRENT_VERSION: str | None = None

# Add the jurist's reference and exact signed hash here only after sign-off.
# Deployment settings and input from the recipient cannot publish a revision.
COUNSEL_APPROVALS: dict[str, dict[str, str]] = {}

OWNER_PUBLICATION = {}


@dataclass(frozen=True)
class Revision:
    version_id: str
    version: str
    version_date: str
    date_label: str
    sha256: str
    asset: Path
    outcome: str

    def document(self):
        try:
            raw = self.asset.read_bytes()
            if hashlib.sha256(
                raw
            ).hexdigest() != self.sha256 or not self.outcome.endswith(
                "_" + self.sha256
            ):
                raise ValueError("Digest mismatch")
            text = raw.decode("utf-8")
        except (OSError, ValueError) as exc:
            raise TermsUnavailable from exc
        return {
            "version_id": self.version_id,
            "version": self.version,
            "version_date": self.version_date,
            "sha256": self.sha256,
            "text": text,
        }


class TermsUnavailable(Exception):
    pass


ARCHIVE = {
    VERSION_ID: Revision(
        VERSION_ID,
        "0.1",
        "2026-11-07",
        "7 november 2026",
        SHA256,
        Path(__file__).resolve().parents[1] / "content" / "demo-membership.md",
        "accepted_mv0_1_" + SHA256,
    ),
}


def current_document():
    if CURRENT_VERSION is None:
        raise TermsUnavailable
    revision = ARCHIVE.get(CURRENT_VERSION)
    if not revision or revision.version_id != CURRENT_VERSION:
        raise TermsUnavailable
    if CURRENT_VERSION not in COUNSEL_APPROVALS:
        raise TermsUnavailable
    approval = COUNSEL_APPROVALS[CURRENT_VERSION]
    if (
        not isinstance(approval, dict)
        or not isinstance(approval.get("ratification"), str)
        or not approval["ratification"].strip()
        or approval.get("sha256") != revision.sha256
    ):
        raise TermsUnavailable
    return revision.document()


def invitation_document(document):
    revision = ARCHIVE[document["version_id"]]
    return {
        **document,
        "presentation": {
            "offer": "Telefonpraktik · 0 kr",
            "counterparty": "Du ingår avtalet med Exempelbolag AB, organisationsnummer 000000-0000.",
            "read": (
                f"Läs och spara medlemsvillkoren för DPP, version {revision.version}, "
                f"{revision.date_label}."
            ),
            "accept": f"Jag godkänner Exempelbolag AB:s medlemsvillkor för DPP, version {revision.version}.",
            "required": ERROR_MESSAGES["practice_terms_required"],
            "book": "Boka praktiktiden",
            "select_slot": "Välj tiden",
            "back": "Tillbaka",
            "save": "Spara villkoren",
            "save_error": "Villkoren kunde inte sparas. Försök igen.",
        },
    }


ERROR_MESSAGES = {
    "practice_terms_required": "Godkänn villkoren för att boka praktiktiden.",
    "practice_terms_changed": "Villkoren för bokningen har ändrats. Hämta inbjudan igen.",
}


def recipient_receipt(row):
    # Resolve the immutable outcome independently of the current approval or head.
    revision = next(
        (r for r in ARCHIVE.values() if r.outcome == row["outcome_code"]), None
    )
    if revision is None:
        raise TermsUnavailable
    document = revision.document()
    booking = str(row["booking_ref"])
    accepted_at = row["accepted_at"]
    schedule = swedish_time.format_booking_schedule(row["starts_at"], row["ends_at"])
    instant = swedish_time.to_swedish(accepted_at).isoformat()
    copy = (
        "Exempelbolag AB · Bokningskvitto för telefonpraktik\n"
        f"Bokningsreferens: {booking}\nBokad tid: {schedule}\nPris: 0 kr\n"
        f"Villkorsversion: {revision.version_id} · {revision.date_label}\n"
        f"Godkänd vid bokningen: {instant}\nSHA-256: {revision.sha256}\n\n"
        + document["text"]
    )
    return {
        **document,
        "booking_ref": booking,
        "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "accepted_at": accepted_at,
        "copy_text": copy,
        "presentation": {
            "accepted": f"Du godkände DPP-villkor version {revision.version} vid bokningen.",
            "read": "Visa bokningskvittot med hela villkorstexten",
            "save": "Spara bokningskvittot",
            "save_error": "Kvittot kunde inte sparas. Försök igen.",
        },
    }


from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response
from psycopg import Error as DatabaseError
from pydantic import BaseModel, ConfigDict, Field

from ..auth import AppEntryUser
from ..db import pool
from ..permissions import AdminEntryUser
from ..services import booking_money_service as money
from ..services import fee_invoice_service as invoices
from ..services import session_ledger_export as ledger
from ..services.teacher_session_service import SessionError

router = APIRouter(tags=["session-bookings"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

TEXTS = {
    "state.paid": "Betald", "state.holding": "Sessionen är genomförd", "state.release_due": "Klar för utbetalning till säljaren",
    "state.objected": "Invändning under handläggning", "state.cancelled_refunding": "Avbokad, återbetalning begärd",
    "state.refunding": "Återbetalning begärd", "state.withdrawn_refunding": "Avtalet ångrat, återbetalning begärd",
    "state.refunded": "Återbetald",
    "state.transfer_requested": "Överföring begärd", "state.transferred": "Överförd", "state.release_blocked": "Överföring spärrad",
    "state.buyer.release_blocked": "Pengarna är kvar hos Aveli. Överföringen väntar.",
    "state.buyer.transfer_requested": "Aveli har begärt överföringen till säljaren och väntar på besked.",
    "state.buyer.transferred": "Säljarens del är överförd.",
    "state.seller.release_due": "Aveli behandlar överföringen av din del till ditt konto hos Stripe.",
    "state.seller.transfer_requested": "Aveli behandlar överföringen av din del till ditt konto hos Stripe.",
    "state.seller.release_blocked": "Överföringen väntar hos Aveli.",
    "state.seller.transferred": "Din del har förts över till ditt konto hos Stripe.",
    "state.objected_after_transfer": "Invändning under handläggning",
    "state.disputed": "Betalningstvist pågår",
    "state.buyer.disputed": "Du har inlett en betalningstvist hos din bank eller kortutgivare. Aveli väntar på utfallet.",
    "state.seller.disputed": "Köparen har inlett en betalningstvist. Din andel förs inte över medan tvisten pågår.",
    "state.dispute_lost": "Betalningstvisten avgjordes till köparens fördel",
    "state.buyer.dispute_lost": "Tvisten avgjordes till din fördel, och du har fått pengarna tillbaka genom din bank eller kortutgivare.",
    "state.seller.dispute_lost": "Tvisten avgjordes till köparens fördel. Ingen del förs över till dig, och en redan överförd del tas tillbaka.",
    "state.dispute_reconciliation": "Betalningstvisten stäms av",
    "state.buyer.dispute_reconciliation": "Tvisten gav dig en del av pengarna tillbaka. Aveli stämmer av resten.",
    "state.seller.dispute_reconciliation": "Tvisten gav köparen en del av pengarna tillbaka. Aveli stämmer av resten innan något förs över.",
    "label.dispute_reconciliation": "Tvisten förlorades på en del av beloppet och kräver avstämning.",
    "state.buyer.objected_after_transfer": "Din invändning handläggs. Säljarens del är redan överförd. Godtas invändningen får du hela beloppet tillbaka.",
    "state.seller.objected_after_transfer": "Köparen har invänt efter överföringen. Godtas invändningen tas din del tillbaka från ditt konto hos Stripe.",
    "state.blocked_refunding": "Aveli har beslutat att köparen får hela beloppet tillbaka",
    "state.buyer.blocked_refunding": "Överföringen till säljaren kunde inte genomföras. Aveli har begärt återbetalning av hela beloppet till dig.",
    "state.seller.blocked_refunding": "Överföringen till dig kunde inte genomföras. Köparen får hela beloppet tillbaka, och ingen del förs över till dig.",
    "compensation.compensation_open": "Aveli tar tillbaka din del från ditt konto hos Stripe.",
    "compensation.seller_debt": "Ditt konto hos Stripe saknar saldo för återtaget. Beloppet står som skuld till Aveli och tas tillbaka när kontot har saldo.",
    "compensation.reversed": "Din del har tagits tillbaka från ditt konto hos Stripe.",
    "label.debt_due": "Betala skulden senast {at} genom att sätta in beloppet på ditt konto hos Stripe. Aveli tar då tillbaka beloppet därifrån.",
    "settlement.debt": "Skuld till Aveli: {amount}. Betala senast {at} genom att sätta in beloppet på ditt konto hos Stripe.",
    "settlement.debt_overdue": "Skulden på {amount} är förfallen sedan {at}. Nya bokningar av dina sessioner är stoppade tills den är betald.",
    "compensation.debt_written_off": "Aveli har skrivit av skulden. Avskrivningen ger dig ingen ny rätt.",
    "action.write_off_debt": "Skriv av säljarskulden",
    "confirm.case.write_off_debt": "Hela beloppet bokförs som Avelis kostnad, och inget mer återtag görs. Köparens återbetalning fortsätter. Beslutet går inte att ändra.",
    "label.seller_debt": "Säljarens konto hos Stripe saknade saldo för återtaget.",
    "tab.settlement": "Avräkning",
    "action.close": "Stäng",
    "settlement.month": "Månad",
    "settlement.sales": "Försäljningar: {count} st, {amount}",
    "settlement.seller_share": "Din andel av försäljningarna: {amount}",
    "settlement.fees": "Avelis förmedlingsavgift: {amount}, varav moms {vat}",
    "settlement.refunds": "Återbetalningar till köpare: {count} st, {amount}",
    "settlement.transfers": "Överfört till ditt konto hos Stripe: {count} st, {amount}",
    "settlement.reversals": "Tillbakatagit från ditt konto hos Stripe: {count} st, {amount}",
    "settlement.invoices": "Fakturor från Aveli",
    "settlement.empty": "Inga fakturor ännu.",
    "invoice.kind.invoice": "Faktura",
    "invoice.kind.credit_note": "Kreditfaktura",
    "invoice.number": "Nummer {number}",
    "invoice.credits": "Krediterar faktura {number}",
    "invoice.issued_on": "Fakturadatum {at}",
    "invoice.issuer": "Utfärdare",
    "invoice.vat_number": "Momsregistreringsnummer {value}",
    "invoice.org_no": "Organisationsnummer {value}",
    "invoice.recipient": "Mottagare",
    "invoice.service": "Förmedlingsavgift för session {at} till totalpriset {price}",
    "invoice.net": "Avgift utan moms: {amount}",
    "invoice.vat": "Moms {rate} %: {amount}",
    "invoice.total": "Att betala: {amount}. Avgiften är redan innehållen ur köparens betalning.",
    "invoice.total.credit_note": "Krediterat belopp: {amount}. Avgiften återgår med köparens återbetalning.",
    "payout.status.none": "Ingen bankutbetalning registrerad vid avläsningen",
    "payout.status.paid": "Kontots senast observerade bankutbetalning är genomförd",
    "payout.status.failed": "Senaste utbetalning misslyckades",
    "payout.status.unknown": "Utbetalningsstatus kunde inte läsas",
    "label.payout_read_at": "Avläst {at}.",
    "action.confirm_held": "Bekräfta att sessionen hölls",
    "action.object": "Invänd",
    "action.withdraw_objection": "Återkalla invändningen",
    "action.cancel": "Avboka",
    "action.report_not_held": "Anmäl att sessionen inte hölls",
    "action.withdraw_contract": "Ångra avtal",
    "action.request_early_start": "Begär att sessionen börjar under ångerfristen",
    "confirm.request_early_start": "Jag ber om en tidigare start i detta exempel.",
    "label.early_start_requested": "Du har begärt att sessionen börjar under ångerfristen.",
    "recovery.title": "Återbetalning vid fel",
    "recovery.intro": "Hämta bokningen med den referens köparen eller säljaren uppger. Ett fel ger köparen hela beloppet tillbaka utan avbokning.",
    "recovery.ref.label": "Bokningsreferens",
    "action.lookup": "Hämta bokningen",
    "recovery.not_offered": "Bokningen kan inte återbetalas som fel i det nuvarande läget.",
    "action.recover_error": "Återbetala vid fel",
    "error_reason.selector": "Vilket fel?",
    "confirm.recover_error": "Köparen får hela beloppet tillbaka, och en redan överförd andel tas tillbaka från säljaren. Beslutet går inte att ändra.",
    "recovery.recorded": "Felet är registrerat. Köparen får hela beloppet tillbaka.",
    "label.booking_ref": "Bokningsreferens: {ref}",
    "error_reason.duplicate_payment": "Dubbel betalning",
    "error_reason.wrong_amount": "Fel belopp",
    "error_reason.wrong_booking": "Fel bokning",
    "error_reason.operator_error": "Fel i handläggningen",
    "action.uphold": "Godta invändningen", "action.reject": "Avslå invändningen",
    "action.refund_buyer": "Hela beloppet tillbaka till köparen",
    "action.rerun": "Kör om",
    "confirm.case.refund_buyer": "Köparen får hela beloppet tillbaka, och ingen del förs över till säljaren. Beslutet går inte att ändra.",
    "label.blocked_case": "Överföringen har väntat i 14 dygn. Endast du kan besluta i ärendet.",
    "label.exhausted.transfer": "Överföringen har inte gått igenom efter upprepade försök.",
    "label.exhausted.refund": "Återbetalningen har inte gått igenom efter upprepade försök.",
    "label.exhausted.reversal": "Återtaget har inte gått igenom efter upprepade försök.",
    "rerun.action_ref.label": "Vad har du åtgärdat?",
    "confirm.object": "Din invändning öppnar ett ärende hos Aveli, som avgörs inom 14 dagar. Godtas den får du pengarna tillbaka.",
    "confirm.report_not_held": "Köparen får hela beloppet tillbaka, och ingen del förs över till dig.",
    "confirm.withdraw_contract": "Du ångrar avtalet. Du får hela beloppet tillbaka senast 14 dagar efter att ångern kom in.",
    "objection.reason.selector": "Varför invänder du?",
    "objection.note.label": "Anteckning (valfritt)",
    "objection.reason.not_held": "Sessionen hölls inte",
    "objection.reason.cut_short": "Sessionen avbröts i förtid",
    "objection.reason.other": "Annat",
    "refund.requested": "Begäran om återbetalning har registrerats i testmiljön.",
    "withdrawal.receipt": "Ditt ångermeddelande kom in {at}.",
    "action.details": "Hantera",
    "tab.cases": "Ärenden",
    "empty.cases": "Inga öppna ärenden.",
    "label.free_cancel_until": "Gratis avbokning till {at}.",
    "label.withdrawal_until": "Ångerrätt till {at}.",
    "label.release_timer": "Säljarens andel kan föras över tidigast {at}.",
    "label.release.confirmation": "Köparen har bekräftat att sessionen hölls.",
    "label.release.timer": "72 timmar har gått sedan sessionens slut.",
    "label.refund_booked": "Återbetalningen är bokförd {at}.",
    "label.case_open": "Invändningen handläggs. Avgörs senast {at}.",
    "label.case_escalated": "Ärendet har gått vidare till Avelis ägare.",
    "label.case_note": "Köparens anteckning: {note}",
    "label.case_reason": "Köparens skäl:",
    "refund.requested.other": "Aveli har begärt återbetalning av hela beloppet till köparen.",
    "label.case.outcome.withdrawn": "Invändningen är återkallad.",
    "label.case.outcome.upheld": "Invändningen godtogs.",
    "label.case.outcome.rejected": "Invändningen avslogs.",
    "label.case.outcome.auto_refund": "Ärendet avgjordes inte i tid, och hela beloppet återbetalas.",
    "label.case.outcome.superseded": "Ärendet stängdes när bokningen avbokades eller ångrades.",
    "confirm.cancel": "Vill du avboka? Hela beloppet betalas tillbaka.",
    "confirm.confirm_held": "Bekräftelsen är slutlig. Därefter kan du inte invända innan säljarens andel har förts över.",
    "confirm.yes": "Ja", "confirm.no": "Avbryt",
    "confirm.case.uphold": "Köparen får hela beloppet tillbaka. Beslutet går inte att ändra.",
    "confirm.case.reject": "Bokningen går vidare mot utbetalning till säljaren. Beslutet går inte att ändra.",
    "error.request_invalid": "Begäran kunde inte behandlas. Hämta det aktuella läget och försök igen.",
    "error.not_found": "Det du söker kunde inte hittas.",
    "error.command_conflict": "Begäran har redan använts med ett annat innehåll. Hämta det registrerade utfallet.",
    "error.not_offered": "Det går inte för den här bokningen just nu. Hämta det aktuella läget.",
    "error.cancellation_too_late": "Gratis avbokning kräver mer än 24 timmar kvar till start. Bokningen står kvar.",
    "error.objection_window_closed": "Det går inte längre att invända mot den här bokningen.",
    "error.state_conflict": "Det går inte i det nuvarande läget. Hämta det aktuella läget.",
    "error.decision_not_authorized": "Du har inte behörighet att hantera pengar för sessioner.",
    "error.vat_basis_missing": "Momsunderlaget för förmedlingsavgiften är inte beslutat.",
    "error.dispute_open": "Det går inte medan en betalningstvist pågår.",
    "error.decision_unavailable": "Ärendet är redan avgjort eller överspelat.",
    "error.reviewer_conflict": "Du kan inte hantera den här bokningen, eftersom du själv är part i den eller står i jäv.",
    "error.processing_unavailable": "Det går inte att bekräfta om begäran registrerades. Hämta det registrerade utfallet eller skicka samma begäran igen.",
}


class CommandWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID


class ObjectionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    reason: str = Field(pattern=r"^(not_held|cut_short|other)$")
    note: str | None = Field(default=None, min_length=1, max_length=money.NOTE_MAX)


class DecisionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    outcome: str = Field(pattern=r"^(uphold|reject|refund_buyer)$")


class ErrorRecoveryWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    error_reason: str = Field(pattern=r"^(duplicate_payment|wrong_amount|wrong_booking|operator_error)$")


class RerunWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    operation: str = Field(pattern=r"^(transfer|refund|reversal)$")
    action_ref: str = Field(min_length=1, max_length=200)


def _refuse_until_lit():
    if not money.BOOKING_MONEY_LIT:
        raise HTTPException(status_code=410, detail="booking_money_not_lit")


async def _run(operation):
    _refuse_until_lit()
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                data = await operation(conn)
        return JSONResponse({"data": data, "texts": TEXTS}, headers=HEADERS)
    except SessionError as exc:
        code = "session_money_" + exc.code
        return JSONResponse({"detail": {"code": code, "message": TEXTS.get("error." + exc.code, TEXTS["error.request_invalid"])}},
                            status_code=exc.status_code, headers=HEADERS)
    except DatabaseError:
        return JSONResponse({"detail": {"code": "session_money_processing_unavailable", "message": TEXTS["error.processing_unavailable"]}},
                            status_code=503, headers=HEADERS)


@router.get("/session-bookings/{booking_ref}")
async def read_booking(booking_ref: UUID, current: AppEntryUser):
    return await _run(lambda conn: money.read(conn, current["id"], booking_ref))


@router.post("/session-bookings/{booking_ref}/confirmations")
async def confirm(booking_ref: UUID, payload: CommandWrite, current: AppEntryUser):
    """S03c: the buyer's final "the session was held"."""
    return await _run(lambda conn: money.confirm(conn, current["id"], booking_ref, payload.command_id))


@router.post("/session-bookings/{booking_ref}/objections")
async def object_to(booking_ref: UUID, payload: ObjectionWrite, current: AppEntryUser):
    """S03d: one case per booking, with a closed reason and an optional note erased when the case closes."""
    return await _run(lambda conn: money.object_to(conn, current["id"], booking_ref, payload.command_id,
                                                   reason=payload.reason, note=payload.note))


@router.post("/session-bookings/{booking_ref}/objection-withdrawals")
async def withdraw_objection(booking_ref: UUID, payload: CommandWrite, current: AppEntryUser):
    """S03e."""
    return await _run(lambda conn: money.withdraw_objection(conn, current["id"], booking_ref, payload.command_id))


@router.post("/session-bookings/{booking_ref}/cancellations")
async def cancel(booking_ref: UUID, payload: CommandWrite, current: AppEntryUser):
    """S03f: the server decides which party cancels and which rule applies."""
    return await _run(lambda conn: money.cancel(conn, current["id"], booking_ref, payload.command_id))


@router.post("/session-bookings/{booking_ref}/not-held-reports")
async def report_not_held(booking_ref: UUID, payload: CommandWrite, current: AppEntryUser):
    """S03t: the seller's report after the planned end."""
    return await _run(lambda conn: money.report_not_held(conn, current["id"], booking_ref, payload.command_id))


@router.post("/session-bookings/{booking_ref}/withdrawals")
async def withdraw_contract(booking_ref: UUID, payload: CommandWrite, current: AppEntryUser):
    """Acknowledge contract withdrawal and include the receipt time."""
    return await _run(lambda conn: money.withdraw_contract(conn, current["id"], booking_ref, payload.command_id))


@router.post("/session-bookings/{booking_ref}/early-starts")
async def request_early_start(booking_ref: UUID, payload: CommandWrite, current: AppEntryUser):
    """KV 5.3: the buyer's explicit request that the session starts within the withdrawal period."""
    return await _run(lambda conn: money.request_early_start(conn, current["id"], booking_ref, payload.command_id))


@router.get("/operator/session-money/bookings/{booking_ref}")
async def review_booking(booking_ref: UUID, current: AdminEntryUser):
    """S03n's lookup: the booking a reviewer outside the parties' circle is about to decide on."""
    return await _run(lambda conn: money.review_booking(conn, current["id"], booking_ref))


@router.post("/operator/session-money/bookings/{booking_ref}/error-recoveries")
async def recover_error(booking_ref: UUID, payload: ErrorRecoveryWrite, current: AdminEntryUser):
    """S03n: full compensation for a closed error cause, decided by a reviewer outside the parties' circle."""
    return await _run(lambda conn: money.recover_error(conn, current["id"], booking_ref, payload.command_id,
                                                       reason=payload.error_reason))


@router.get("/operator/session-money/cases")
async def case_queue(current: AdminEntryUser):
    """S03k for objection cases: only those the reviewer may decide, with the note."""
    return await _run(lambda conn: money.case_queue(conn, current["id"]))


@router.post("/operator/session-money/cases/{case_ref}/decisions")
async def decide(case_ref: UUID, payload: DecisionWrite, current: AdminEntryUser):
    """S03m: ``uphold`` or ``reject``; the case ref is the booking's ref, one case per booking."""
    return await _run(lambda conn: money.decide_case(conn, current["id"], case_ref, payload.command_id, outcome=payload.outcome))


@router.post("/operator/session-money/bookings/{booking_ref}/reruns")
async def rerun(booking_ref: UUID, payload: RerunWrite, current: AdminEntryUser):
    return await _run(lambda conn: money.rerun(conn, current["id"], booking_ref, payload.command_id,
                                               operation=payload.operation, action_ref=payload.action_ref))


class WriteOffWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    note: str | None = Field(default=None, min_length=1, max_length=500)


class VatBasisWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    valid_from: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$")
    rate_bp: int = Field(ge=0, le=2500)
    issuer_name: str = Field(min_length=1, max_length=200)
    issuer_org_no: str = Field(pattern=r"^[0-9]{6}-[0-9]{4}$")
    issuer_address: str = Field(min_length=1, max_length=300)
    vat_number: str = Field(pattern=r"^SE[0-9]{12}$")
    decision_ref: str = Field(min_length=1, max_length=300)


@router.post("/operator/session-money/bookings/{booking_ref}/debt-write-offs")
async def write_off_debt(booking_ref: UUID, payload: WriteOffWrite, current: AdminEntryUser):
    return await _run(lambda conn: money.write_off_debt(conn, current["id"], booking_ref, payload.command_id, note=payload.note))


@router.post("/operator/session-money/vat-basis")
async def record_vat_basis(payload: VatBasisWrite, current: AdminEntryUser):
    return await _run(lambda conn: invoices.record_vat_basis(conn, current["id"], **payload.model_dump()))


@router.get("/session-money/fee-invoices")
async def fee_invoices(current: AppEntryUser):
    """SV 7.5: the seller's own invoices and credit notes for Aveli's fee."""
    return await _run(lambda conn: invoices.seller_invoices(conn, current["id"]))


@router.get("/session-money/fee-invoices/{invoice_id}")
async def fee_invoice(invoice_id: UUID, current: AppEntryUser):
    return await _run(lambda conn: invoices.seller_invoice(conn, current["id"], invoice_id))


@router.get("/session-money/statements/{month}")
async def statement(month: str, current: AppEntryUser):
    """SV 7.5: the seller's monthly statement of sales, fees and refunds, read from the bookings' facts."""
    return await _run(lambda conn: invoices.statement(conn, current["id"], month))


@router.get("/operator/session-money/ledger/{month}")
async def ledger_export(month: str, current: AdminEntryUser):
    _refuse_until_lit()
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                body = await ledger.export(conn, current["id"], month)
    except SessionError as exc:
        return JSONResponse({"detail": {"code": "session_money_" + exc.code,
                                        "message": TEXTS.get("error." + exc.code, TEXTS["error.request_invalid"])}},
                            status_code=exc.status_code, headers=HEADERS)
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={**HEADERS, "Content-Disposition": f'attachment; filename="aveli-sessioner-{month}.csv"'})

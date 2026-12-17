"""Pure UTC calendar and source-specific membership credit projection.

Callers supply verified finite coverage only. Stripe trial dates, unverified
invoice periods and open-ended free access are not payment evidence.
Persistence assigns the sequence under the canonical user's row lock.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Sequence

TERMS_VERSION = 'education_package_v3'
CALENDAR_POLICY = 'utc_clamp_v1'
MEMBERSHIP_EXTENSION_POLICY = 'append_paid_coverage_v1'
COURSE_ACCESS_POLICY = 'retained_purchase_access_v1'

def utc(value: datetime) -> datetime:
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('An aware timestamp is required')
    return value.astimezone(timezone.utc)

def education_months(value: int) -> int:
    if type(value) is not int or value not in (9,12):
        raise ValueError('membership_terms_invalid')
    return value

def add_calendar_months_utc(value: datetime, months: int) -> datetime:
    value=utc(value)
    if type(months) is not int or months < 0:
        raise ValueError('Nonnegative integer calendar months required')
    year,month=divmod(value.year*12+value.month-1+months,12)
    month+=1
    return value.replace(year=year,month=month,day=min(value.day,monthrange(year,month)[1]))

@dataclass(frozen=True)
class CoveragePeriod:
    start: datetime
    end: datetime

    def __post_init__(self):
        object.__setattr__(self,'start',utc(self.start))
        object.__setattr__(self,'end',utc(self.end))
        if self.end < self.start: raise ValueError('Coverage ends before it starts')


@dataclass(frozen=True)
class VerifiedCoveragePeriod(CoveragePeriod):
    verified_at: datetime

    def __post_init__(self):
        super().__post_init__()
        object.__setattr__(self,'verified_at',utc(self.verified_at))

@dataclass(frozen=True)
class VerifiedPaidPeriod(VerifiedCoveragePeriod):
    """A positive provider-verified recurring invoice line."""


def contiguous_coverage_end(at: datetime, periods: Iterable[CoveragePeriod]) -> datetime:
    """Union overlapping/adjacent paid or included periods; never sum duplicates."""
    end=utc(at)
    for period in sorted(periods,key=lambda p:(p.start,p.end)):
        if period.start > end: break
        end=max(end,period.end)
    return end

@dataclass(frozen=True)
class MembershipGrant:
    id: str
    order_id: str
    sequence: int
    months: int
    training_start: datetime
    training_end: datetime
    base_coverage_end: datetime
    period: CoveragePeriod

    def __post_init__(self):
        education_months(self.months)
        if type(self.sequence) is not int or self.sequence < 1: raise ValueError('Invalid credit sequence')
        for name in ('training_start','training_end','base_coverage_end'):
            object.__setattr__(self,name,utc(getattr(self,name)))
        if self.training_end!=add_calendar_months_utc(self.training_start,self.months): raise ValueError('Training calendar mismatch')
        if self.period.start != max(self.training_start,self.base_coverage_end): raise ValueError('Credit base mismatch')
        if self.period.end!=add_calendar_months_utc(self.period.start,self.months): raise ValueError('Credit calendar mismatch')

def build_membership_grant(*, credit_id: str, order_id: str, sequence: int, months: int,
                           fulfilled_at: datetime, verified_coverage: Iterable[CoveragePeriod]=()) -> MembershipGrant:
    months=education_months(months)
    start=utc(fulfilled_at)
    base=contiguous_coverage_end(start,verified_coverage)
    return MembershipGrant(credit_id,order_id,sequence,months,start,add_calendar_months_utc(start,months),
                           base,CoveragePeriod(base,add_calendar_months_utc(base,months)))

@dataclass(frozen=True)
class MembershipReversal:
    id: str
    order_id: str
    sequence: int
    reversal_of: str
    occurred_at: datetime
    period: CoveragePeriod

    def __post_init__(self):
        object.__setattr__(self,'occurred_at',utc(self.occurred_at))
        if type(self.sequence) is not int or self.sequence < 1: raise ValueError('Invalid credit sequence')

def remaining_reversal_period(period: CoveragePeriod, refunded_at: datetime) -> CoveragePeriod:
    at=utc(refunded_at)
    start=max(at,period.start)
    return CoveragePeriod(at,at) if start>=period.end else CoveragePeriod(start,period.end)

def project_credit_periods(entries: Sequence[MembershipGrant|MembershipReversal], *,
                           verified_paid_periods: Iterable[CoveragePeriod]=(),
                           verified_included_periods: Iterable[VerifiedCoveragePeriod]=()) -> dict[str,CoveragePeriod]:
    """Replay saved sequence; refunds move only later, unstarted source credits.

    The original journal remains unchanged. A paid-period projection is an
    entitlement input, never authority to move a confirmed billing promise.
    """
    ordered=sorted(entries,key=lambda e:e.sequence)
    if len({e.sequence for e in ordered})!=len(ordered) or len({e.id for e in ordered})!=len(ordered):
        raise ValueError('Duplicate journal identity/sequence')
    grants:dict[str,MembershipGrant]={}
    periods:dict[str,CoveragePeriod]={}
    reversed_ids:set[str]=set()
    order_ids:set[str]=set()
    paid=tuple((*verified_paid_periods,*verified_included_periods))
    def rebase_paid_boundary(at=None):
        # A delayed invoice for the paid boundary can arrive after fulfillment.
        # Only periods beginning by the originally accepted credit boundary
        # can move that source; ordinary renewals after the included period
        # must never make an old package grow again.
        for grant in sorted(grants.values(),key=lambda g:g.sequence):
            if grant.id in reversed_ids: continue
            eligible=[p for p in paid if p.start<=grant.period.start and
                (at is None or not isinstance(p,VerifiedCoveragePeriod) or p.verified_at<=at)]
            earlier=[periods[g.id] for g in grants.values() if g.sequence<grant.sequence]
            base=max(periods[grant.id].start,contiguous_coverage_end(grant.training_start,(*eligible,*earlier)))
            if base>periods[grant.id].start:
                periods[grant.id]=CoveragePeriod(base,add_calendar_months_utc(base,grant.months))
    for entry in ordered:
        if isinstance(entry,MembershipGrant):
            if entry.order_id in order_ids: raise ValueError('Duplicate order grant')
            grants[entry.id]=entry;periods[entry.id]=entry.period;order_ids.add(entry.order_id)
            continue
        source=grants.get(entry.reversal_of)
        if source is None or source.order_id!=entry.order_id or source.id in reversed_ids:
            raise ValueError('Invalid reversal source')
        rebase_paid_boundary(entry.occurred_at)
        original=periods[source.id]
        if entry.period != remaining_reversal_period(original,entry.occurred_at):
            raise ValueError('Reversal interval does not match its source')
        reversed_ids.add(source.id)
        if entry.period.start==entry.period.end: continue  # Fully consumed: no reflow.
        periods[source.id]=CoveragePeriod(original.start,min(original.end,entry.period.start))
        for grant in sorted(grants.values(),key=lambda g:g.sequence):
            current=periods[grant.id]
            if grant.sequence<=source.sequence or grant.id in reversed_ids or current.start<=entry.occurred_at:
                continue
            earlier=[periods[g.id] for g in grants.values() if g.sequence<grant.sequence]
            known_paid=[p for p in paid if not isinstance(p,VerifiedCoveragePeriod) or p.verified_at<=entry.occurred_at]
            base=contiguous_coverage_end(entry.occurred_at,(*known_paid,*earlier))
            periods[grant.id]=CoveragePeriod(base,add_calendar_months_utc(base,grant.months))
    rebase_paid_boundary()
    return periods

def billing_target_at(*, entitlement_end: datetime, billing_not_before: datetime|None) -> datetime:
    end=utc(entitlement_end)
    return max(end,utc(billing_not_before)) if billing_not_before is not None else end

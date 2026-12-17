import assert from 'node:assert/strict';
import test from 'node:test';
import { classifyReply, digest, preview, summarize } from './handoff.mjs';

const draft = {
  campaign: 'practice', creative: 'lesson-card', headline: 'Explore a sample lesson',
  landingPath: '/offers/intro', approved: true,
};
const receipt = {
  order: 'order-one', campaign: draft.campaign, consent: true, amountMinor: 25000,
  currency: 'SEK', httpStatus: 200, reply: { events_received: 1 },
};
const report = (...receipts) => summarize({
  campaign: draft.campaign, receipts,
  insights: { currency: 'SEK', spendMinor: 1500, purchases: 0 },
});

test('manual handoff always starts paused and discards unspecified fields', () => {
  const pkg = preview({ ...draft, status: 'ACTIVE', internalNote: 'discard' });
  assert.equal(pkg.status, 'PAUSED');
  assert.equal(pkg.channel, 'manual');
  assert.ok(!('internalNote' in pkg));
  assert.equal(digest(pkg), digest(preview(draft)));
  assert.throws(() => preview({ ...draft, approved: false }));
  assert.throws(() => preview({ ...draft, landingPath: '//invalid' }));
});

test('a successful HTTP call alone does not confirm delivery', () => {
  assert.equal(classifyReply(200, { events_received: 0 }), 'zero_received');
  assert.equal(classifyReply(200, { events_received: '1' }), 'unknown');
  assert.equal(classifyReply(204), 'unknown');
  assert.equal(classifyReply(503, { events_received: 1 }), 'transport_error');
});

test('keep consent, duplicate delivery, revenue and attribution distinct', () => {
  const result = report(receipt, receipt, { ...receipt, order: 'order-two', consent: false },
    { ...receipt, order: 'order-three', reply: { events_received: 0 } });
  assert.deepEqual(result, {
    campaign: 'practice', currency: 'SEK', eligibleOrders: 2, duplicates: 1,
    acknowledged: 1, revenueMinor: 50000, attributedByProvider: 0, spendMinor: 1500,
    costPerAttributedPurchaseMinor: null,
  });
});

test('a mismatch needs reconciliation', () => {
  assert.throws(() => report(receipt, { ...receipt, amountMinor: 10 }), /Conflicting/);
  assert.throws(() => report({ ...receipt, currency: 'EUR' }), /Currency/);
});

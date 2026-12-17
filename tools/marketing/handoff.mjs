/**
 * Provider-independent handoff for a synthetic campaign.
 * No accounts, SDKs, browser storage or outbound requests are used here.
 */
import { createHash } from 'node:crypto';

function count(n, field) {
  if (!Number.isSafeInteger(n) || n < 0) throw new RangeError(field);
  return n;
}

function code(value) {
  if (typeof value !== 'string' || !/^[a-z][a-z0-9-]{0,40}$/.test(value)) {
    throw new TypeError('Expected a campaign or creative slug');
  }
  return value;
}

export function preview({ campaign, creative, headline, landingPath, approved }) {
  if (approved !== true) throw new Error('Review the copy and creative first');
  if (typeof headline !== 'string' || !headline.trim() || headline.length > 120) {
    throw new Error('Expected a short headline');
  }
  if (typeof landingPath !== 'string' || !/^\/offers\/[a-z0-9-]+$/.test(landingPath)) {
    throw new Error('Use an offer path without a host or tracking parameters');
  }
  return Object.freeze({
    channel: 'manual',
    status: 'PAUSED',
    campaign: code(campaign),
    creative: code(creative),
    headline: headline.trim(),
    landingPath,
  });
}

// Distinguish an acknowledgement from a successful HTTP request.
// A receipt is still not an attribution or a payment receipt.
export function classifyReply(status, body) {
  if (!Number.isInteger(status) || status < 200 || status >= 300) return 'transport_error';
  if (body?.events_received === 1) return 'acknowledged';
  if (body?.events_received === 0) return 'zero_received';
  return 'unknown';
}

export function summarize({ campaign, receipts, insights }) {
  code(campaign);
  const transactions = new Map();
  let duplicates = 0;
  let revenueMinor = 0;
  let acknowledged = 0;
  for (const event of receipts) {
    if (event.campaign !== campaign || event.consent !== true) continue;
    if (event.currency !== insights.currency) throw new Error('Currency mismatch');
    const order = code(event.order);
    const amount = count(event.amountMinor, 'amountMinor');
    const prior = transactions.get(order);
    if (prior !== undefined) {
      if (prior !== amount) throw new Error('Conflicting receipt');
      duplicates++;
      continue;
    }
    transactions.set(order, amount);
    revenueMinor = count(revenueMinor + amount, 'revenueMinor');
    if (classifyReply(event.httpStatus, event.reply) === 'acknowledged') acknowledged++;
  }
  const spendMinor = count(insights.spendMinor, 'spendMinor');
  const attributed = count(insights.purchases, 'purchases');
  return {
    campaign,
    currency: insights.currency,
    eligibleOrders: transactions.size,
    duplicates,
    acknowledged,
    revenueMinor,
    attributedByProvider: attributed,
    spendMinor,
    costPerAttributedPurchaseMinor: attributed ? Math.round(spendMinor / attributed) : null,
  };
}

export function digest(pkg) {
  return createHash('sha256').update(JSON.stringify(pkg)).digest('hex');
}

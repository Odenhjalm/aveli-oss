// Install @netlify/blobs in the host project to use the optional storage adapter.
export const CONSENT_CHOICES = ['granted', 'declined'] as const;

export const MAX_CONSENT_VERSION = 64;

export const MAX_BODY_BYTES = 256;

export const MAX_DAILY_COUNT = 100000;

export const ANONYMOUS_CONSENT_STORE_NAME = 'example-consent-counter';

export const ANONYMOUS_CONSENT_STORE_REGION = 'eu-central-1';

export const ANONYMOUS_CONSENT_KEY_PREFIX = 'anonymous-consent';

export const ANONYMOUS_CONSENT_COUNTER_PATH = '/_aveli/consent-count';

const MAX_CAS_ATTEMPTS = 6;

export type ConsentCount = {
  readonly day: string;
  readonly choice: string;
  readonly consentVersion: number;
};

export type BodyRejection =
  | 'not-json'
  | 'not-an-object'
  | 'unknown-field'
  | 'missing-field'
  | 'bad-choice'
  | 'bad-version';

export type ParsedBody =
  | { readonly body: { readonly choice: string; readonly consentVersion: number } }
  | { readonly rejected: BodyRejection };

export type CounterStore = {
  getWithMetadata: (
    key: string,
    options?: { type?: 'text' }
  ) => Promise<{ data: string | null; etag?: string } | null>;
  set: (
    key: string,
    value: string,
    options?: { onlyIfMatch?: string; onlyIfNew?: boolean }
  ) => Promise<{ modified: boolean; etag?: string }>;
};

export type AnonymousConsentCounterContext = {
  waitUntil: (promise: Promise<unknown>) => void;
};

export function utcDay(nowMs: number): string {
  return new Date(nowMs).toISOString().slice(0, 10);
}

export function sendsJson(raw: string | null): boolean {
  if (raw === null) return false;
  return raw.split(';')[0].trim().toLowerCase() === 'application/json';
}

export function parseDecisionBody(text: string): ParsedBody {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (_) {
    return { rejected: 'not-json' };
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return { rejected: 'not-an-object' };
  }
  const fields = parsed as Record<string, unknown>;
  for (const key of Object.keys(fields)) {
    if (key !== 'choice' && key !== 'consent_version') {
      return { rejected: 'unknown-field' };
    }
  }
  if (!('choice' in fields) || !('consent_version' in fields)) {
    return { rejected: 'missing-field' };
  }
  const choice = fields.choice;
  if (typeof choice !== 'string') return { rejected: 'bad-choice' };
  let accepted: string | null = null;
  for (const allowed of CONSENT_CHOICES) {
    if (allowed === choice) accepted = allowed;
  }
  if (accepted === null) return { rejected: 'bad-choice' };
  const version = fields.consent_version;
  if (typeof version !== 'number' || !Number.isInteger(version)) {
    return { rejected: 'bad-version' };
  }
  if (version < 1 || version > MAX_CONSENT_VERSION) {
    return { rejected: 'bad-version' };
  }
  return { body: { choice: accepted, consentVersion: version } };
}

export async function readBoundedBody(
  request: { body?: ReadableStream<Uint8Array> | null },
  maxBytes: number
): Promise<{ text: string } | { rejected: 'too-large' }> {
  const stream = request.body;
  if (stream === null || stream === undefined) return { text: '' };
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value === undefined) continue;
      total += value.byteLength;
      if (total > maxBytes) {
        try {
          await reader.cancel();
        } catch (_) {}
        return { rejected: 'too-large' };
      }
      chunks.push(value);
    }
  } finally {
    try {
      reader.releaseLock();
    } catch (_) {}
  }
  const joined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    joined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { text: new TextDecoder().decode(joined) };
}

export function counterKey(count: ConsentCount): string {
  return (
    `${ANONYMOUS_CONSENT_KEY_PREFIX}/${count.day}/` +
    `${count.consentVersion}/${count.choice}`
  );
}

export async function recordDecision(
  count: ConsentCount,
  store: CounterStore
): Promise<boolean> {
  const key = counterKey(count);
  for (let attempt = 0; attempt < MAX_CAS_ATTEMPTS; attempt += 1) {
    const current = await store.getWithMetadata(key, { type: 'text' });
    if (current === null) {
      const created = await store.set(key, '1', { onlyIfNew: true });
      if (created.modified) return true;
      continue;
    }
    const existing = parseCount(current.data);
    if (existing >= MAX_DAILY_COUNT) return false;
    const next = String(existing + 1);
    if (current.etag === undefined) {
      await store.set(key, next);
      return true;
    }
    const updated = await store.set(key, next, { onlyIfMatch: current.etag });
    if (updated.modified) return true;
  }
  return false;
}

const RESPONSE_HEADERS: Record<string, string> = {
  'cache-control': 'no-store, max-age=0'
};

export default async function anonymousConsentCounter(
  request: Request,
  context: AnonymousConsentCounterContext
): Promise<Response> {
  try {
    if (request.method !== 'POST') return bodyless(405);
    if (!sendsJson(request.headers.get('content-type'))) return bodyless(415);
    const read = await readBoundedBody(request, MAX_BODY_BYTES);
    if ('rejected' in read) return bodyless(413);
    const parsed = parseDecisionBody(read.text);
    if ('rejected' in parsed) return bodyless(400);
    const count: ConsentCount = {
      day: utcDay(Date.now()),
      choice: parsed.body.choice,
      consentVersion: parsed.body.consentVersion
    };
    context.waitUntil(recordDecisionInStore(count));
    return bodyless(202);
  } catch (_) {
    return bodyless(202);
  }
}

async function recordDecisionInStore(count: ConsentCount): Promise<void> {
  try {
    const adapter = '@netlify/blobs';
    const { getStore } = await import(adapter);
    const store = getStore({
      name: ANONYMOUS_CONSENT_STORE_NAME,
      consistency: 'strong',
      region: ANONYMOUS_CONSENT_STORE_REGION
    });
    await recordDecision(count, store as unknown as CounterStore);
  } catch (_) {
  }
}

function bodyless(status: number): Response {
  return new Response(null, { status, headers: RESPONSE_HEADERS });
}

function parseCount(text: string | null): number {
  if (text === null) return 0;
  if (!/^\d+$/.test(text)) return 0;
  const parsed = Number(text);
  return Number.isSafeInteger(parsed) ? parsed : 0;
}

// Install @netlify/blobs in the host project to use the optional storage adapter.
import {
  ARRIVAL_COUNTER_KEY_PREFIX,
  ARRIVAL_COUNTER_STORE_NAME,
  ARRIVAL_COUNTER_STORE_REGION,
} from './arrival-counter.ts';

export const ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR =
  'AVELI_ARRIVAL_COUNTER_READ_TOKEN';

const MIN_TOKEN_LENGTH = 24;

const JSON_HEADERS: Record<string, string> = {
  'content-type': 'application/json; charset=utf-8',
  'cache-control': 'no-store, max-age=0',
  'x-robots-tag': 'noindex, nofollow',
};

export type DaySummary = Record<string, number>;

export type CounterSummary = {
  days: Record<string, DaySummary>;
  total: number;
};

export type CounterListStore = {
  list: (options?: {
    prefix?: string;
  }) => Promise<{ blobs: Array<{ key: string }> }>;
  get: (key: string, options?: { type?: 'text' }) => Promise<string | null>;
};

export type ArrivalCounterReadContext = {
  store?: CounterListStore;
};

export function bearerTokenFrom(header: string | null): string | null {
  if (header === null) return null;
  const match = /^bearer\s+(.+)$/i.exec(header.trim());
  if (match === null) return null;
  const token = match[1].trim();
  return token.length > 0 ? token : null;
}

export function tokensMatch(expected: string, presented: string): boolean {
  if (expected.length === 0 || presented.length === 0) return false;
  if (expected.length !== presented.length) return false;
  let difference = 0;
  for (let index = 0; index < expected.length; index += 1) {
    difference |= expected.charCodeAt(index) ^ presented.charCodeAt(index);
  }
  return difference === 0;
}

export function parseCounterKey(
  key: string
): { day: string; bucket: string } | null {
  const segments = key.split('/');
  if (segments.length !== 3) return null;
  const [prefix, day, bucket] = segments;
  if (prefix !== ARRIVAL_COUNTER_KEY_PREFIX) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
  if (!/^[a-z0-9-]+$/.test(bucket)) return null;
  return { day, bucket };
}

export function summariseCounters(
  entries: Array<{ key: string; value: string | null }>
): CounterSummary {
  const days: Record<string, DaySummary> = {};
  let total = 0;
  for (const entry of entries) {
    const parsed = parseCounterKey(entry.key);
    if (parsed === null) continue;
    if (entry.value === null || !/^\d+$/.test(entry.value)) continue;
    const count = Number(entry.value);
    if (!Number.isSafeInteger(count)) continue;
    const day = days[parsed.day] ?? (days[parsed.day] = { total: 0 });
    day[parsed.bucket] = (day[parsed.bucket] ?? 0) + count;
    day.total += count;
    total += count;
  }
  return { days, total };
}

export default async function arrivalCounterRead(
  request: Request,
  context: ArrivalCounterReadContext
): Promise<Response> {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return json(405, { error: 'method not allowed' });
  }

  const expected = (readEnv(ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR) ?? '').trim();
  if (expected.length < MIN_TOKEN_LENGTH) {
    return json(503, {
      error: 'arrival counter read path is not configured',
      hint: `set the ${ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR} environment variable to a random value of at least ${MIN_TOKEN_LENGTH} characters`,
    });
  }

  const presented = bearerTokenFrom(request.headers.get('authorization'));
  if (presented === null || !tokensMatch(expected, presented)) {
    return json(401, { error: 'unauthorized' });
  }

  try {
    const store = context.store ?? (await openStore());
    const prefix = `${ARRIVAL_COUNTER_KEY_PREFIX}/`;
    const listed = await store.list({ prefix });
    const entries = await Promise.all(
      listed.blobs.map(async (blob) => ({
        key: blob.key,
        value: await store.get(blob.key, { type: 'text' }),
      }))
    );
    const summary = summariseCounters(entries);
    return json(200, {
      store: ARRIVAL_COUNTER_STORE_NAME,
      region: ARRIVAL_COUNTER_STORE_REGION,
      days: summary.days,
      total: summary.total,
    });
  } catch (_) {
    return json(500, { error: 'arrival counter store unavailable' });
  }
}

async function openStore(): Promise<CounterListStore> {
  const adapter = '@netlify/blobs';
    const { getStore } = await import(adapter);
  return getStore({
    name: ARRIVAL_COUNTER_STORE_NAME,
    consistency: 'strong',
    region: ARRIVAL_COUNTER_STORE_REGION,
  }) as unknown as CounterListStore;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body, null, 2), {
    status,
    headers: JSON_HEADERS,
  });
}

function readEnv(name: string): string | undefined {
  try {
    return (
      globalThis as {
        Netlify?: { env?: { get?: (name: string) => string | undefined } };
      }
    ).Netlify?.env?.get?.(name);
  } catch (_) {
    return undefined;
  }
}

// Install @netlify/blobs in the host project to use the optional storage adapter.
export const UTM_CONTENT_BUCKETS = [
  'demo-group-1',
  'demo-group-2',
  'demo-group-3',
  'demo-group-4',
  'demo-group-5',
  'demo-group-6',
  'demo-group-7',
  'demo-group-8',
] as const;

export const OTHER_BUCKET = 'other';

export const ARRIVAL_COUNTER_STORE_NAME = 'example-arrival-counter';

export const ARRIVAL_COUNTER_STORE_REGION = 'eu-central-1';

export const ARRIVAL_COUNTER_KEY_PREFIX = 'arrivals';

const MAX_UTM_CONTENT_LENGTH = 64;

const MAX_CAS_ATTEMPTS = 6;

export type Arrival = {
  readonly day: string;
  readonly bucket: string;
};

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

export type ArrivalCounterContext = {
  waitUntil: (promise: Promise<unknown>) => void;
};

export function utcDay(nowMs: number): string {
  return new Date(nowMs).toISOString().slice(0, 10);
}

export function resolveContentBucket(raw: string | null): string {
  if (raw === null) return OTHER_BUCKET;
  if (raw.length > MAX_UTM_CONTENT_LENGTH) return OTHER_BUCKET;
  const normalized = raw.trim().toLowerCase();
  for (const allowed of UTM_CONTENT_BUCKETS) {
    if (allowed === normalized) return allowed;
  }
  return OTHER_BUCKET;
}

export function classifyArrival(rawUrl: string, nowMs: number): Arrival | null {
  let params: URLSearchParams;
  try {
    params = new URL(rawUrl).searchParams;
  } catch (_) {
    return null;
  }

  const carriesFbclid = params.has('fbclid');
  const utmSource = (params.get('utm_source') ?? '').trim().toLowerCase();
  if (!carriesFbclid && utmSource !== 'meta') return null;

  return {
    day: utcDay(nowMs),
    bucket: resolveContentBucket(params.get('utm_content')),
  };
}

export function counterKey(arrival: Arrival): string {
  return `${ARRIVAL_COUNTER_KEY_PREFIX}/${arrival.day}/${arrival.bucket}`;
}

export async function recordArrival(
  arrival: Arrival,
  store: CounterStore
): Promise<boolean> {
  const key = counterKey(arrival);
  for (let attempt = 0; attempt < MAX_CAS_ATTEMPTS; attempt += 1) {
    const current = await store.getWithMetadata(key, { type: 'text' });
    if (current === null) {
      const created = await store.set(key, '1', { onlyIfNew: true });
      if (created.modified) return true;
      continue;
    }
    const next = String(parseCount(current.data) + 1);
    if (current.etag === undefined) {
      await store.set(key, next);
      return true;
    }
    const updated = await store.set(key, next, { onlyIfMatch: current.etag });
    if (updated.modified) return true;
  }
  return false;
}

export default function arrivalCounter(
  request: Request,
  context: ArrivalCounterContext
): void {
  try {
    const arrival = classifyArrival(request.url, Date.now());
    if (arrival === null) return;
    context.waitUntil(recordArrivalInStore(arrival));
  } catch (_) {
  }
}

async function recordArrivalInStore(arrival: Arrival): Promise<void> {
  try {
    const adapter = '@netlify/blobs';
    const { getStore } = await import(adapter);
    const store = getStore({
      name: ARRIVAL_COUNTER_STORE_NAME,
      consistency: 'strong',
      region: ARRIVAL_COUNTER_STORE_REGION,
    });
    await recordArrival(arrival, store as unknown as CounterStore);
  } catch (_) {
  }
}

function parseCount(text: string | null): number {
  if (text === null) return 0;
  if (!/^\d+$/.test(text)) return 0;
  const parsed = Number(text);
  return Number.isSafeInteger(parsed) ? parsed : 0;
}

// Install @netlify/blobs in the host project to use the optional storage adapter.
import {
  ANONYMOUS_CONSENT_KEY_PREFIX,
  ANONYMOUS_CONSENT_STORE_NAME,
  ANONYMOUS_CONSENT_STORE_REGION,
  CONSENT_CHOICES,
  MAX_CONSENT_VERSION,
  MAX_DAILY_COUNT
} from './anonymous-consent-counter.ts';

export const ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR =
  'AVELI_ANONYMOUS_CONSENT_COUNTER_READ_TOKEN';

export const ANONYMOUS_CONSENT_COUNTER_READ_PATH = '/_aveli/consent-summary';

const MIN_TOKEN_LENGTH = 24;

export const POPULATION = 'visitors_without_an_account';

export const POPULATION_NOTE =
  'Talen beskriver banderollsvar från besökare som INTE hade något konto när ' +
  'de svarade. De beskriver inte inloggade medlemmars beslut — den ' +
  'populationen förs i samtyckesboken och läses på ' +
  '/admin/marketing/consent-ledger-summary. De två mätningarna beskriver ' +
  'olika människor och får varken summeras eller jämföras.';

export const TAMPER_NOTE =
  'Skrivvägen är oautentiserad. Den som känner till den kan öka talen, men ' +
  'inte minska dem, inte läsa dem, inte skapa nya nycklar och inte datera om ' +
  'ett dygn. Talen är alltså indikativa, inte manipulationssäkra. Ett dygn ' +
  'vars värde står exakt på taket räknar inte längre och är ingen mätning.';

const JSON_HEADERS: Record<string, string> = {
  'content-type': 'application/json; charset=utf-8',
  'cache-control': 'no-store, max-age=0',
  'x-robots-tag': 'noindex, nofollow'
};

export type DaySummary = {
  decisions: number;
  granted: number;
  declined: number;
  capped: boolean;
  by_consent_version: Record<string, Record<string, number>>;
};

export type CounterSummary = {
  days: Record<string, DaySummary>;
  totals: { decisions: number; granted: number; declined: number };
  capped: boolean;
};

export type CounterListStore = {
  list: (options?: {
    prefix?: string;
  }) => Promise<{ blobs: Array<{ key: string }> }>;
  get: (key: string, options?: { type?: 'text' }) => Promise<string | null>;
};

export type AnonymousConsentCounterReadContext = {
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
): { day: string; consentVersion: string; choice: string } | null {
  const segments = key.split('/');
  if (segments.length !== 4) return null;
  const [prefix, day, consentVersion, choice] = segments;
  if (prefix !== ANONYMOUS_CONSENT_KEY_PREFIX) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
  if (!/^\d{1,3}$/.test(consentVersion)) return null;
  const version = Number(consentVersion);
  if (version < 1 || version > MAX_CONSENT_VERSION) return null;
  let known = false;
  for (const allowed of CONSENT_CHOICES) {
    if (allowed === choice) known = true;
  }
  if (!known) return null;
  return { day, consentVersion, choice };
}

export function summariseCounters(
  entries: Array<{ key: string; value: string | null }>
): CounterSummary {
  const days: Record<string, DaySummary> = {};
  const totals = { decisions: 0, granted: 0, declined: 0 };
  let anyCapped = false;
  for (const entry of entries) {
    const parsed = parseCounterKey(entry.key);
    if (parsed === null) continue;
    if (entry.value === null || !/^\d+$/.test(entry.value)) continue;
    const count = Number(entry.value);
    if (!Number.isSafeInteger(count)) continue;
    const day =
      days[parsed.day] ??
      (days[parsed.day] = {
        decisions: 0,
        granted: 0,
        declined: 0,
        capped: false,
        by_consent_version: {}
      });
    const versions =
      day.by_consent_version[parsed.consentVersion] ??
      (day.by_consent_version[parsed.consentVersion] = {});
    versions[parsed.choice] = (versions[parsed.choice] ?? 0) + count;
    day.decisions += count;
    totals.decisions += count;
    if (parsed.choice === 'granted') {
      day.granted += count;
      totals.granted += count;
    } else {
      day.declined += count;
      totals.declined += count;
    }
    if (count >= MAX_DAILY_COUNT) {
      day.capped = true;
      anyCapped = true;
    }
  }
  return { days, totals, capped: anyCapped };
}

export default async function anonymousConsentCounterRead(
  request: Request,
  context: AnonymousConsentCounterReadContext
): Promise<Response> {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return json(405, { error: 'method not allowed' });
  }

  const expected = (
    readEnv(ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR) ?? ''
  ).trim();
  if (expected.length < MIN_TOKEN_LENGTH) {
    return json(503, {
      error: 'anonymous consent counter read path is not configured',
      hint:
        `set the ${ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR} environment ` +
        `variable to a random value of at least ${MIN_TOKEN_LENGTH} characters`
    });
  }

  const presented = bearerTokenFrom(request.headers.get('authorization'));
  if (presented === null || !tokensMatch(expected, presented)) {
    return json(401, { error: 'unauthorized' });
  }

  try {
    const store = context.store ?? (await openStore());
    const prefix = `${ANONYMOUS_CONSENT_KEY_PREFIX}/`;
    const listed = await store.list({ prefix });
    const entries = await Promise.all(
      listed.blobs.map(async (blob) => ({
        key: blob.key,
        value: await store.get(blob.key, { type: 'text' })
      }))
    );
    const summary = summariseCounters(entries);
    return json(200, {
      store: ANONYMOUS_CONSENT_STORE_NAME,
      region: ANONYMOUS_CONSENT_STORE_REGION,
      population: POPULATION,
      population_note: POPULATION_NOTE,
      tamper_note: TAMPER_NOTE,
      ceiling: MAX_DAILY_COUNT,
      capped: summary.capped,
      days: summary.days,
      totals: summary.totals
    });
  } catch (_) {
    return json(500, { error: 'anonymous consent counter store unavailable' });
  }
}

async function openStore(): Promise<CounterListStore> {
  const adapter = '@netlify/blobs';
    const { getStore } = await import(adapter);
  return getStore({
    name: ANONYMOUS_CONSENT_STORE_NAME,
    consistency: 'strong',
    region: ANONYMOUS_CONSENT_STORE_REGION
  }) as unknown as CounterListStore;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body, null, 2), {
    status,
    headers: JSON_HEADERS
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

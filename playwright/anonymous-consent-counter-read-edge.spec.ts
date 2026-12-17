import { test, expect } from '@playwright/test';
import anonymousConsentCounterRead, {
  ANONYMOUS_CONSENT_COUNTER_READ_PATH,
  ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR,
  POPULATION,
  bearerTokenFrom,
  parseCounterKey,
  summariseCounters,
  tokensMatch
} from '../frontend/netlify/edge-functions/anonymous-consent-counter-read';
import { MAX_DAILY_COUNT } from '../frontend/netlify/edge-functions/anonymous-consent-counter';

const TOKEN = 'a-long-random-operator-token-value-0123456789';
const ARRIVAL_TOKEN_ENV_VAR = 'AVELI_ARRIVAL_COUNTER_READ_TOKEN';
const READ_URL = `https://example.invalid${ANONYMOUS_CONSENT_COUNTER_READ_PATH}`;

function withNetlifyEnv<T>(values: Record<string, string>, body: () => T): T {
  const globals = globalThis as { Netlify?: unknown };
  const original = globals.Netlify;
  globals.Netlify = {
    env: { get: (name: string) => values[name] }
  };
  try {
    return body();
  } finally {
    globals.Netlify = original;
  }
}

function fakeStore(entries: Record<string, string>) {
  return {
    async list(options?: { prefix?: string }) {
      const prefix = options?.prefix ?? '';
      return {
        blobs: Object.keys(entries)
          .filter((key) => key.startsWith(prefix))
          .map((key) => ({ key, etag: 'e' })),
        directories: []
      };
    },
    async get(key: string) {
      return entries[key] ?? null;
    }
  };
}

function authorized(entries: Record<string, string>) {
  return withNetlifyEnv(
    { [ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
    () =>
      anonymousConsentCounterRead(
        new Request(READ_URL, { headers: { authorization: `Bearer ${TOKEN}` } }),
        { store: fakeStore(entries) } as never
      )
  );
}

test.describe('anonymous consent counter read path — what protects it', () => {
  test('without its token environment variable it refuses, it does not open', async () => {
    const response = await withNetlifyEnv({}, () =>
      anonymousConsentCounterRead(new Request(READ_URL), {} as never)
    );
    expect(response.status).toBe(503);
    expect(response.headers.get('cache-control')).toContain('no-store');
    expect(JSON.stringify(await response.json())).not.toContain(TOKEN);
  });

  test('the arrival counter token does NOT open this door', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_TOKEN_ENV_VAR]: TOKEN },
      () =>
        anonymousConsentCounterRead(
          new Request(READ_URL, { headers: { authorization: `Bearer ${TOKEN}` } }),
          {} as never
        )
    );
    expect(response.status).toBe(503);
  });

  test('its environment variable is its own and is not the arrival counter’s', () => {
    expect(ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR).toBe(
      'AVELI_ANONYMOUS_CONSENT_COUNTER_READ_TOKEN'
    );
    expect(ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR).not.toBe(
      ARRIVAL_TOKEN_ENV_VAR
    );
  });

  test('a token that is too short to be a secret is treated as absent', async () => {
    for (const tooShort of ['', '   ', 'short', '0123456789012345678901']) {
      const response = await withNetlifyEnv(
        { [ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR]: tooShort },
        () =>
          anonymousConsentCounterRead(
            new Request(READ_URL, {
              headers: { authorization: `Bearer ${tooShort}` }
            }),
            {} as never
          )
      );
      expect(response.status).toBe(503);
    }
  });

  test('a configured door refuses every wrong credential with 401', async () => {
    for (const header of [
      undefined,
      'Bearer wrong',
      `Bearer ${TOKEN}x`,
      `Bearer ${TOKEN.slice(0, -1)}`,
      TOKEN,
      `Basic ${TOKEN}`,
      'Bearer '
    ]) {
      const response = await withNetlifyEnv(
        { [ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
        () =>
          anonymousConsentCounterRead(
            new Request(
              READ_URL,
              header === undefined
                ? {}
                : { headers: { authorization: header } }
            ),
            { store: fakeStore({}) } as never
          )
      );
      expect(response.status).toBe(401);
    }
  });

  test('a method other than GET or HEAD is refused', async () => {
    for (const method of ['POST', 'PUT', 'DELETE', 'PATCH']) {
      const response = await withNetlifyEnv(
        { [ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
        () =>
          anonymousConsentCounterRead(
            new Request(READ_URL, {
              method,
              headers: { authorization: `Bearer ${TOKEN}` }
            }),
            {} as never
          )
      );
      expect(response.status).toBe(405);
    }
  });

  test('the comparison does not return early on the first differing byte', () => {
    expect(tokensMatch(TOKEN, TOKEN)).toBe(true);
    expect(tokensMatch(TOKEN, `x${TOKEN.slice(1)}`)).toBe(false);
    expect(tokensMatch(TOKEN, `${TOKEN.slice(0, -1)}x`)).toBe(false);
    expect(tokensMatch('', '')).toBe(false);
    expect(tokensMatch(TOKEN, '')).toBe(false);
    expect(tokensMatch('', TOKEN)).toBe(false);
  });

  test('the bearer credential is read exactly', () => {
    expect(bearerTokenFrom(`Bearer ${TOKEN}`)).toBe(TOKEN);
    expect(bearerTokenFrom(`bearer ${TOKEN}`)).toBe(TOKEN);
    expect(bearerTokenFrom(`  Bearer   ${TOKEN}  `)).toBe(TOKEN);
    expect(bearerTokenFrom(null)).toBeNull();
    expect(bearerTokenFrom('Bearer')).toBeNull();
    expect(bearerTokenFrom(TOKEN)).toBeNull();
  });

  test('the read path never sets a cookie and asks not to be indexed', async () => {
    const response = await authorized({});
    expect(response.headers.get('set-cookie')).toBeNull();
    expect(response.headers.get('x-robots-tag')).toBe('noindex, nofollow');
  });
});

test.describe('anonymous consent counter read path — the keys it will read', () => {
  test('a well-formed key is parsed into its three bounded parts', () => {
    expect(parseCounterKey('anonymous-consent/2026-09-15/2/granted')).toEqual({
      day: '2026-09-15',
      consentVersion: '2',
      choice: 'granted'
    });
  });

  test('anything outside the bounded shape is ignored rather than reported', () => {
    for (const key of [
      'anonymous-consent/2026-09-15/2',
      'anonymous-consent/2026-09-15/2/granted/extra',
      'arrivals/2026-09-15/2/granted',
      'anonymous-consent/15-09-2026/2/granted',
      'anonymous-consent/2026-09-15/0/granted',
      'anonymous-consent/2026-09-15/999/granted',
      'anonymous-consent/2026-09-15/2/accepted',
      'anonymous-consent/2026-09-15/2/GRANTED',
      'anonymous-consent/2026-09-15/x/granted'
    ]) {
      expect(parseCounterKey(key)).toBeNull();
    }
  });

  test('a stray key in the store cannot appear in the summary', () => {
    const summary = summariseCounters([
      { key: 'anonymous-consent/2026-09-15/2/granted', value: '4' },
      { key: 'anonymous-consent/2026-09-15/2/smuggled-id-a1b2', value: '9' },
      { key: 'some/other/thing/entirely', value: '11' },
      { key: 'anonymous-consent/2026-09-15/2/declined', value: 'not-a-number' },
      { key: 'anonymous-consent/2026-09-15/2/declined', value: null }
    ]);
    expect(summary.days).toEqual({
      '2026-09-15': {
        decisions: 4,
        granted: 4,
        declined: 0,
        capped: false,
        by_consent_version: { '2': { granted: 4 } }
      }
    });
    expect(summary.totals).toEqual({ decisions: 4, granted: 4, declined: 0 });
    expect(JSON.stringify(summary)).not.toContain('smuggled-id-a1b2');
  });

  test('days, choices and versions are grouped, and a capped bucket is flagged', () => {
    const summary = summariseCounters([
      { key: 'anonymous-consent/2026-09-15/2/granted', value: '12' },
      { key: 'anonymous-consent/2026-09-15/2/declined', value: '3' },
      { key: 'anonymous-consent/2026-09-15/1/declined', value: '1' },
      {
        key: 'anonymous-consent/2026-09-16/2/granted',
        value: String(MAX_DAILY_COUNT)
      }
    ]);
    expect(summary.days['2026-09-15']).toEqual({
      decisions: 16,
      granted: 12,
      declined: 4,
      capped: false,
      by_consent_version: {
        '1': { declined: 1 },
        '2': { granted: 12, declined: 3 }
      }
    });
    expect(summary.days['2026-09-16'].capped).toBe(true);
    expect(summary.capped).toBe(true);
    expect(summary.totals).toEqual({
      decisions: 16 + MAX_DAILY_COUNT,
      granted: 12 + MAX_DAILY_COUNT,
      declined: 4
    });
  });
});

test.describe('anonymous consent counter read path — what it says about itself', () => {
  test('the response identifies the measured population', async () => {
    const response = await authorized({
      'anonymous-consent/2026-09-15/2/granted': '12',
      'anonymous-consent/2026-09-15/2/declined': '3'
    });
    expect(response.status).toBe(200);
    const body = (await response.json()) as Record<string, unknown>;
    expect(body.population).toBe(POPULATION);
    expect(body.population).toBe('visitors_without_an_account');
    const note = String(body.population_note);
    expect(note).toContain('besökare');
    expect(note).toContain('inte');
    expect(note).toContain('konto');
    expect(note).toContain('summeras');
  });

  test('it says plainly that the numbers can be inflated', async () => {
    const response = await authorized({});
    const body = (await response.json()) as Record<string, unknown>;
    const note = String(body.tamper_note);
    expect(note).toContain('oautentiserad');
    expect(note).toContain('indikativa');
    expect(body.ceiling).toBe(MAX_DAILY_COUNT);
  });

  test('the whole response is days, versions, choices and integers', async () => {
    const response = await authorized({
      'anonymous-consent/2026-09-15/2/granted': '12',
      'anonymous-consent/2026-09-14/2/declined': '5'
    });
    const body = (await response.json()) as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual([
      'capped',
      'ceiling',
      'days',
      'population',
      'population_note',
      'region',
      'store',
      'tamper_note',
      'totals'
    ]);
    expect(body.store).toBe('example-consent-counter');
    expect(body.region).toBe('eu-central-1');
    expect(body.totals).toEqual({ decisions: 17, granted: 12, declined: 5 });
    expect(Object.keys(body.days as object).sort()).toEqual([
      '2026-09-14',
      '2026-09-15'
    ]);
  });

  test('no identifier of any shape can appear in the response', async () => {
    const response = await authorized({
      'anonymous-consent/2026-09-15/2/granted': '12'
    });
    const raw = await response.text();
    expect(raw).not.toMatch(
      /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
    );
    expect(raw).not.toMatch(/\b\d{1,3}(\.\d{1,3}){3}\b/);
    expect(raw).not.toContain('@');
    expect(raw).not.toContain('_fbp');
    expect(raw).not.toContain('user_id');
  });

  test('an unreadable store is a 500, never an empty success', async () => {
    const broken = {
      async list() {
        throw new Error('store unavailable');
      },
      async get() {
        return null;
      }
    };
    const response = await withNetlifyEnv(
      { [ANONYMOUS_CONSENT_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        anonymousConsentCounterRead(
          new Request(READ_URL, { headers: { authorization: `Bearer ${TOKEN}` } }),
          { store: broken } as never
        )
    );
    expect(response.status).toBe(500);
  });
});

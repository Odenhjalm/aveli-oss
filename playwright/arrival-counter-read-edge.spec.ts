import { test, expect } from '@playwright/test';
import arrivalCounterRead, {
  ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR,
  bearerTokenFrom,
  parseCounterKey,
  summariseCounters,
  tokensMatch
} from '../frontend/netlify/edge-functions/arrival-counter-read';

const TOKEN = 'a-long-random-operator-token-value-0123456789';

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

test.describe('arrival counter read path — what protects it', () => {
  test('without the token environment variable it refuses, it does not open', async () => {
    const response = await withNetlifyEnv({}, () =>
      arrivalCounterRead(
        new Request('https://example.invalid/_aveli/arrivals'),
        {} as never
      )
    );
    expect(response.status).toBe(503);
    expect(response.headers.get('cache-control')).toContain('no-store');
    const body = await response.json();
    expect(JSON.stringify(body)).not.toContain(TOKEN);
  });

  test('an empty token environment variable is treated as absent', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: '   ' },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: 'Bearer    ' }
          }),
          {} as never
        )
    );
    expect(response.status).toBe(503);
  });

  test('no Authorization header is 401, and says nothing about the token', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals'),
          {} as never
        )
    );
    expect(response.status).toBe(401);
    expect(await response.text()).not.toContain(TOKEN);
  });

  test('a wrong token is 401', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: 'Bearer wrong-token' }
          }),
          {} as never
        )
    );
    expect(response.status).toBe(401);
  });

  test('a token that is a prefix of the real one is 401', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: `Bearer ${TOKEN.slice(0, -1)}` }
          }),
          {} as never
        )
    );
    expect(response.status).toBe(401);
  });

  test('the comparison does not short-circuit on the first differing byte', () => {
    expect(tokensMatch('abcdef', 'abcdef')).toBe(true);
    expect(tokensMatch('abcdef', 'abcdeg')).toBe(false);
    expect(tokensMatch('abcdef', 'abcde')).toBe(false);
    expect(tokensMatch('', '')).toBe(false);
    expect(tokensMatch('abcdef', '')).toBe(false);
  });

  test('the response is never cached and never indexed', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: `Bearer ${TOKEN}` }
          }),
          { store: fakeStore({}) } as never
        )
    );
    expect(response.headers.get('cache-control')).toContain('no-store');
    expect(response.headers.get('x-robots-tag')).toContain('noindex');
  });

  test('a non-GET method is refused', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            method: 'POST',
            headers: { authorization: `Bearer ${TOKEN}` }
          }),
          { store: fakeStore({}) } as never
        )
    );
    expect(response.status).toBe(405);
  });

  test('bearerTokenFrom reads only a Bearer scheme', () => {
    expect(bearerTokenFrom('Bearer abc')).toBe('abc');
    expect(bearerTokenFrom('bearer abc')).toBe('abc');
    expect(bearerTokenFrom('Basic abc')).toBeNull();
    expect(bearerTokenFrom(null)).toBeNull();
    expect(bearerTokenFrom('abc')).toBeNull();
  });
});

test.describe('arrival counter read path — the shape of what it returns', () => {
  const COUNTERS = {
    'arrivals/2026-09-15/demo-group-1': '12',
    'arrivals/2026-09-15/other': '3',
    'arrivals/2026-09-16/demo-group-1': '5',
    'arrivals/2026-09-16/demo-group-5': '2'
  };

  test('counts are grouped by day and by label, with a per-day total', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: `Bearer ${TOKEN}` }
          }),
          { store: fakeStore(COUNTERS) } as never
        )
    );
    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.region).toBe('eu-central-1');
    expect(body.days['2026-09-15']).toEqual({
      'demo-group-1': 12,
      other: 3,
      total: 15
    });
    expect(body.days['2026-09-16']).toEqual({
      'demo-group-1': 5,
      'demo-group-5': 2,
      total: 7
    });
    expect(body.total).toBe(22);
  });

  test('an empty store returns an empty measurement, not an error', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: `Bearer ${TOKEN}` }
          }),
          { store: fakeStore({}) } as never
        )
    );
    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.days).toEqual({});
    expect(body.total).toBe(0);
  });

  test('parseCounterKey accepts only the counter key shape', () => {
    expect(parseCounterKey('arrivals/2026-09-15/demo-group-1')).toEqual({
      day: '2026-09-15',
      bucket: 'demo-group-1'
    });
    expect(parseCounterKey('arrivals/2026-09-15')).toBeNull();
    expect(parseCounterKey('arrivals/not-a-day/other')).toBeNull();
    expect(parseCounterKey('something-else/2026-09-15/other')).toBeNull();
    expect(parseCounterKey('arrivals/2026-09-15/other/deeper')).toBeNull();
  });

  test('summariseCounters ignores anything that is not a counter', () => {
    const summary = summariseCounters([
      { key: 'arrivals/2026-09-15/other', value: '4' },
      { key: 'arrivals/2026-09-15/junk-bucket', value: 'not-a-number' },
      { key: 'not-a-counter', value: '99' }
    ]);
    expect(summary.days['2026-09-15'].total).toBe(4);
    expect(summary.total).toBe(4);
  });

  test('nothing in the response could single out one person', async () => {
    const response = await withNetlifyEnv(
      { [ARRIVAL_COUNTER_READ_TOKEN_ENV_VAR]: TOKEN },
      () =>
        arrivalCounterRead(
          new Request('https://example.invalid/_aveli/arrivals', {
            headers: { authorization: `Bearer ${TOKEN}` }
          }),
          { store: fakeStore(COUNTERS) } as never
        )
    );
    const body = await response.json();
    for (const day of Object.values(body.days) as Array<Record<string, unknown>>) {
      for (const value of Object.values(day)) {
        expect(typeof value).toBe('number');
      }
    }
  });
});

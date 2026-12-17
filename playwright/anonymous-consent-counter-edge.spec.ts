import { test, expect } from '@playwright/test';
import anonymousConsentCounter, {
  ANONYMOUS_CONSENT_COUNTER_PATH,
  ANONYMOUS_CONSENT_KEY_PREFIX,
  ANONYMOUS_CONSENT_STORE_NAME,
  ANONYMOUS_CONSENT_STORE_REGION,
  CONSENT_CHOICES,
  MAX_BODY_BYTES,
  MAX_CONSENT_VERSION,
  MAX_DAILY_COUNT,
  counterKey,
  parseDecisionBody,
  readBoundedBody,
  recordDecision,
  sendsJson,
  utcDay
} from '../frontend/netlify/edge-functions/anonymous-consent-counter';

const MARKED_HEADER_VALUE = 'MARKED-HEADER-THIS-MUST-APPEAR-NOWHERE-9f3a1c';
const MARKED_BODY_VALUE = 'MARKED-BODY-THIS-MUST-APPEAR-NOWHERE-7b21de';
const MARKED_IP = '203.0.113.77';

const DAY_MS = Date.UTC(2026, 8, 15, 12, 0, 0);

const JSON_HEADERS = { 'content-type': 'application/json' };

function fakeStore() {
  const entries = new Map<string, { value: string; etag: string }>();
  const writes: Array<{ key: string; value: string }> = [];
  let etagCounter = 0;
  return {
    entries,
    writes,
    async getWithMetadata(key: string) {
      const found = entries.get(key);
      if (found === undefined) return null;
      return { data: found.value, etag: found.etag, metadata: {} };
    },
    async set(
      key: string,
      value: string,
      options?: { onlyIfMatch?: string; onlyIfNew?: boolean }
    ) {
      const found = entries.get(key);
      if (options?.onlyIfNew === true && found !== undefined) {
        return { modified: false };
      }
      if (
        options?.onlyIfMatch !== undefined &&
        (found === undefined || found.etag !== options.onlyIfMatch)
      ) {
        return { modified: false };
      }
      etagCounter += 1;
      const etag = `etag-${etagCounter}`;
      entries.set(key, { value, etag });
      writes.push({ key, value });
      return { modified: true, etag };
    }
  };
}

function everythingWritten(store: ReturnType<typeof fakeStore>): string {
  return JSON.stringify({
    writes: store.writes,
    entries: Array.from(store.entries.entries())
  });
}

function post(body: string, headers: Record<string, string> = JSON_HEADERS) {
  return new Request(`https://example.invalid${ANONYMOUS_CONSENT_COUNTER_PATH}`, {
    method: 'POST',
    headers,
    body
  });
}

async function handle(request: Request, extraContext: object = {}) {
  const scheduled: Array<Promise<unknown>> = [];
  const response = await anonymousConsentCounter(request, {
    waitUntil: (p: Promise<unknown>) => scheduled.push(p),
    ...extraContext
  } as never);
  return { response, scheduled };
}

async function captureLogs(run: () => Promise<void>): Promise<string> {
  const logged: string[] = [];
  const original = {
    log: console.log,
    warn: console.warn,
    error: console.error,
    info: console.info,
    debug: console.debug
  };
  const sink = (...args: unknown[]) => logged.push(args.join(' '));
  console.log = sink;
  console.warn = sink;
  console.error = sink;
  console.info = sink;
  console.debug = sink;
  try {
    await run();
  } finally {
    console.log = original.log;
    console.warn = original.warn;
    console.error = original.error;
    console.info = original.info;
    console.debug = original.debug;
  }
  return logged.join('\n');
}

test.describe('anonymous consent counter — the body schema is exactly two fields', () => {
  test('both answers are accepted', () => {
    for (const choice of CONSENT_CHOICES) {
      const parsed = parseDecisionBody(
        JSON.stringify({ choice, consent_version: 2 })
      );
      expect(parsed).toEqual({ body: { choice, consentVersion: 2 } });
    }
  });

  test('an extra field is REFUSED, not ignored', () => {
    expect(
      parseDecisionBody(
        JSON.stringify({
          choice: 'granted',
          consent_version: 2,
          device_id: MARKED_BODY_VALUE
        })
      )
    ).toEqual({ rejected: 'unknown-field' });
  });

  test('an extra field is refused even when it looks harmless', () => {
    for (const extra of [
      { day: '2026-09-15' },
      { ts: 1757937600000 },
      { session_id: 'abc' },
      { utm_content: 'demo-group-1' },
      { fbclid: 'IwAR-whatever' },
      { '': '' }
    ]) {
      expect(
        parseDecisionBody(
          JSON.stringify({ choice: 'declined', consent_version: 2, ...extra })
        )
      ).toEqual({ rejected: 'unknown-field' });
    }
  });

  test('a missing field is refused', () => {
    expect(parseDecisionBody(JSON.stringify({ choice: 'granted' }))).toEqual({
      rejected: 'missing-field'
    });
    expect(parseDecisionBody(JSON.stringify({ consent_version: 2 }))).toEqual({
      rejected: 'missing-field'
    });
    expect(parseDecisionBody('{}')).toEqual({ rejected: 'missing-field' });
  });

  test('an unknown choice is refused and never becomes a key', () => {
    for (const choice of [
      'GRANTED',
      ' granted',
      'granted ',
      'accepted',
      MARKED_BODY_VALUE,
      '',
      '../../escaped'
    ]) {
      expect(
        parseDecisionBody(JSON.stringify({ choice, consent_version: 2 }))
      ).toEqual({ rejected: 'bad-choice' });
    }
  });

  test('a choice that is not a string is refused', () => {
    for (const choice of [1, true, null, ['granted'], { choice: 'granted' }]) {
      expect(
        parseDecisionBody(JSON.stringify({ choice, consent_version: 2 }))
      ).toEqual({ rejected: 'bad-choice' });
    }
  });

  test('the consent version is a bounded integer', () => {
    for (const consent_version of [1, 2, MAX_CONSENT_VERSION]) {
      expect(
        parseDecisionBody(JSON.stringify({ choice: 'granted', consent_version }))
      ).toEqual({ body: { choice: 'granted', consentVersion: consent_version } });
    }
    for (const consent_version of [
      0,
      -1,
      MAX_CONSENT_VERSION + 1,
      1.5,
      '2',
      null,
      true,
      1e400
    ]) {
      expect(
        parseDecisionBody(JSON.stringify({ choice: 'granted', consent_version }))
      ).toEqual({ rejected: 'bad-version' });
    }
  });

  test('the version bound is what keeps the key space finite', () => {
    const minted = new Set<string>();
    for (let version = -50; version < 500; version += 1) {
      const parsed = parseDecisionBody(
        JSON.stringify({ choice: 'granted', consent_version: version })
      );
      if ('body' in parsed) {
        minted.add(
          counterKey({
            day: '2026-09-15',
            choice: parsed.body.choice,
            consentVersion: parsed.body.consentVersion
          })
        );
      }
    }
    expect(minted.size).toBe(MAX_CONSENT_VERSION);
  });

  test('a body that is not a JSON object is refused', () => {
    expect(parseDecisionBody('not json at all')).toEqual({
      rejected: 'not-json'
    });
    expect(parseDecisionBody('')).toEqual({ rejected: 'not-json' });
    expect(parseDecisionBody('[]')).toEqual({ rejected: 'not-an-object' });
    expect(parseDecisionBody('null')).toEqual({ rejected: 'not-an-object' });
    expect(parseDecisionBody('"granted"')).toEqual({
      rejected: 'not-an-object'
    });
    expect(parseDecisionBody('42')).toEqual({ rejected: 'not-an-object' });
  });
});

test.describe('anonymous consent counter — what the endpoint refuses', () => {
  test('a valid answer is accepted with 202 and no body', async () => {
    const { response, scheduled } = await handle(
      post(JSON.stringify({ choice: 'granted', consent_version: 2 }))
    );
    expect(response.status).toBe(202);
    expect(await response.text()).toBe('');
    expect(scheduled).toHaveLength(1);
  });

  test('a method other than POST is refused and schedules nothing', async () => {
    for (const method of ['GET', 'PUT', 'DELETE', 'PATCH', 'OPTIONS']) {
      const { response, scheduled } = await handle(
        new Request(`https://example.invalid${ANONYMOUS_CONSENT_COUNTER_PATH}`, {
          method
        })
      );
      expect(response.status).toBe(405);
      expect(scheduled).toHaveLength(0);
    }
  });

  test('a body that is not declared JSON is refused with 415', async () => {
    for (const contentType of [
      'text/plain;charset=UTF-8',
      'application/x-www-form-urlencoded',
      'multipart/form-data; boundary=x',
      'application/json-patch+json',
      ''
    ]) {
      const { response, scheduled } = await handle(
        post(JSON.stringify({ choice: 'granted', consent_version: 2 }), {
          'content-type': contentType
        })
      );
      expect(response.status).toBe(415);
      expect(scheduled).toHaveLength(0);
    }
  });

  test('a JSON content type with a charset is accepted', () => {
    expect(sendsJson('application/json')).toBe(true);
    expect(sendsJson('application/json; charset=utf-8')).toBe(true);
    expect(sendsJson('APPLICATION/JSON')).toBe(true);
    expect(sendsJson(null)).toBe(false);
  });

  test('an oversized body is refused with 413 and never parsed', async () => {
    const oversized = JSON.stringify({
      choice: 'granted',
      consent_version: 2,
      padding: MARKED_BODY_VALUE.repeat(200)
    });
    expect(oversized.length).toBeGreaterThan(MAX_BODY_BYTES);
    const { response, scheduled } = await handle(post(oversized));
    expect(response.status).toBe(413);
    expect(scheduled).toHaveLength(0);
  });

  test('the body reader abandons an oversized stream rather than buffering it', async () => {
    const chunk = new TextEncoder().encode('x'.repeat(64));
    let produced = 0;
    const stream = new ReadableStream<Uint8Array>({
      pull(controller) {
        produced += 1;
        if (produced > 1000) {
          controller.close();
          return;
        }
        controller.enqueue(chunk);
      }
    });
    const read = await readBoundedBody({ body: stream }, MAX_BODY_BYTES);
    expect(read).toEqual({ rejected: 'too-large' });
    expect(produced).toBeLessThan(10);
  });

  test('an extra field is refused by the endpoint with 400 and writes nothing', async () => {
    const { response, scheduled } = await handle(
      post(
        JSON.stringify({
          choice: 'granted',
          consent_version: 2,
          visitor: MARKED_BODY_VALUE
        })
      )
    );
    expect(response.status).toBe(400);
    expect(scheduled).toHaveLength(0);
  });

  test('a missing body is refused', async () => {
    const { response, scheduled } = await handle(
      new Request(`https://example.invalid${ANONYMOUS_CONSENT_COUNTER_PATH}`, {
        method: 'POST',
        headers: JSON_HEADERS
      })
    );
    expect(response.status).toBe(400);
    expect(scheduled).toHaveLength(0);
  });
});

test.describe('anonymous consent counter — only the choice and the version are stored', () => {
  test('a marked value in the body reaches nothing, because the body is refused', async () => {
    let status = 0;
    const logs = await captureLogs(async () => {
      const { response, scheduled } = await handle(
        post(
          JSON.stringify({
            choice: 'granted',
            consent_version: 2,
            marker: MARKED_BODY_VALUE
          })
        )
      );
      status = response.status;
      expect(scheduled).toHaveLength(0);
    });
    expect(status).toBe(400);
    expect(logs).not.toContain(MARKED_BODY_VALUE);
  });

  test('a marked value in the headers reaches nothing written or logged', async () => {
    const logs = await captureLogs(async () => {
      const { response } = await handle(
        new Request(
          `https://example.invalid${ANONYMOUS_CONSENT_COUNTER_PATH}?marker=${MARKED_BODY_VALUE}`,
          {
            method: 'POST',
            headers: {
              'content-type': 'application/json',
              'user-agent': MARKED_HEADER_VALUE,
              cookie: `_fbp=${MARKED_HEADER_VALUE}`,
              referer: `https://example.invalid/kurs/${MARKED_HEADER_VALUE}`,
              'x-nf-client-connection-ip': MARKED_IP,
              'accept-language': MARKED_HEADER_VALUE
            },
            body: JSON.stringify({ choice: 'declined', consent_version: 2 })
          }
        ),
        {
          ip: MARKED_IP,
          geo: { city: MARKED_HEADER_VALUE },
          cookies: {
            get: () => MARKED_HEADER_VALUE,
            set: () => {
              throw new Error('the counter must never set a cookie');
            }
          }
        }
      );
      expect(response.status).toBe(202);
    });
    expect(logs).not.toContain(MARKED_HEADER_VALUE);
    expect(logs).not.toContain(MARKED_IP);
  });

  test('everything written for a real answer is a day, a version, a choice and an integer', async () => {
    const store = fakeStore();
    await recordDecision(
      { day: '2026-09-15', choice: 'granted', consentVersion: 2 },
      store as never
    );
    expect(everythingWritten(store)).toBe(
      JSON.stringify({
        writes: [{ key: 'anonymous-consent/2026-09-15/2/granted', value: '1' }],
        entries: [
          [
            'anonymous-consent/2026-09-15/2/granted',
            { value: '1', etag: 'etag-1' }
          ]
        ]
      })
    );
  });

  test('every stored key and value matches the closed shape', async () => {
    const store = fakeStore();
    for (const choice of CONSENT_CHOICES) {
      await recordDecision(
        { day: '2026-09-16', choice, consentVersion: 2 },
        store as never
      );
    }
    for (const [key, entry] of store.entries) {
      expect(key).toMatch(
        new RegExp(
          `^${ANONYMOUS_CONSENT_KEY_PREFIX}/\\d{4}-\\d{2}-\\d{2}/\\d+/(granted|declined)$`
        )
      );
      expect(entry.value).toMatch(/^\d+$/);
    }
  });

  test('the counter never contacts any network of its own', async () => {
    const originalFetch = globalThis.fetch;
    const calls: unknown[] = [];
    globalThis.fetch = ((...args: unknown[]) => {
      calls.push(args);
      throw new Error('the counter must make no outbound call');
    }) as never;
    try {
      const { response } = await handle(
        post(JSON.stringify({ choice: 'granted', consent_version: 2 }))
      );
      expect(response.status).toBe(202);
    } finally {
      globalThis.fetch = originalFetch;
    }
    expect(calls).toEqual([]);
  });
});

test.describe('anonymous consent counter — nothing is finer than the UTC day', () => {
  test('the day is the UTC day', () => {
    expect(utcDay(Date.UTC(2026, 8, 15, 23, 59, 59))).toBe('2026-09-15');
    expect(utcDay(Date.UTC(2026, 8, 16, 0, 0, 1))).toBe('2026-09-16');
  });

  test('a Stockholm evening after 22:00 CEST is already the next UTC day', () => {
    expect(utcDay(Date.UTC(2026, 8, 15, 23, 30))).toBe('2026-09-15');
    expect(utcDay(Date.UTC(2026, 8, 16, 0, 30))).toBe('2026-09-16');
  });

  test('the caller cannot supply a time, or a day, at all', () => {
    for (const field of [
      { decided_at: '2026-09-15T22:13:02.216Z' },
      { day: '2001-01-01' },
      { now: DAY_MS },
      { timestamp: DAY_MS }
    ]) {
      expect(
        parseDecisionBody(
          JSON.stringify({ choice: 'granted', consent_version: 2, ...field })
        )
      ).toEqual({ rejected: 'unknown-field' });
    }
  });

  test('the day stays the UTC day when the session clock is Europe/Stockholm', () => {
    const original = process.env.TZ;
    try {
      process.env.TZ = 'Europe/Stockholm';
      const lateEvening = Date.UTC(2026, 8, 15, 22, 30);
      expect(utcDay(lateEvening)).toBe('2026-09-15');

      const localDay = [
        new Date(lateEvening).getFullYear(),
        String(new Date(lateEvening).getMonth() + 1).padStart(2, '0'),
        String(new Date(lateEvening).getDate()).padStart(2, '0')
      ].join('-');
      expect(localDay).toBe('2026-09-16');
      expect(utcDay(lateEvening)).not.toBe(localDay);
    } finally {
      if (original === undefined) {
        delete process.env.TZ;
      } else {
        process.env.TZ = original;
      }
    }
  });

  test('the store key carries the day and nothing finer', () => {
    const key = counterKey({
      day: utcDay(Date.UTC(2026, 8, 15, 22, 13, 2, 216)),
      choice: 'declined',
      consentVersion: 2
    });
    expect(key).toBe('anonymous-consent/2026-09-15/2/declined');
    expect(key).not.toContain('22');
    expect(key).not.toContain(':');
  });
});

test.describe('anonymous consent counter — the visitor is left untouched', () => {
  test('no response ever carries a Set-Cookie', async () => {
    for (const request of [
      post(JSON.stringify({ choice: 'granted', consent_version: 2 })),
      post('nonsense'),
      new Request(`https://example.invalid${ANONYMOUS_CONSENT_COUNTER_PATH}`, {
        method: 'GET'
      })
    ]) {
      const { response } = await handle(request);
      expect(response.headers.get('set-cookie')).toBeNull();
      expect(response.headers.get('cache-control')).toBe('no-store, max-age=0');
    }
  });

  test('the handler never sets a cookie through the context either', async () => {
    const cookieCalls: unknown[] = [];
    await handle(post(JSON.stringify({ choice: 'granted', consent_version: 2 })), {
      cookies: {
        set: (...args: unknown[]) => cookieCalls.push(args),
        delete: (...args: unknown[]) => cookieCalls.push(args)
      }
    });
    expect(cookieCalls).toEqual([]);
  });

  test('the handler never reads the response chain', async () => {
    let nextCalls = 0;
    await handle(post(JSON.stringify({ choice: 'granted', consent_version: 2 })), {
      next: () => {
        nextCalls += 1;
        throw new Error('the counter must never read a response');
      }
    });
    expect(nextCalls).toBe(0);
  });

  test('the write is scheduled after the response, never awaited before it', async () => {
    let released = () => {};
    const blocked = new Promise<void>((resolve) => {
      released = resolve;
    });
    const { response } = await handle(
      post(JSON.stringify({ choice: 'declined', consent_version: 2 })),
      { waitUntil: () => blocked }
    );
    expect(response.status).toBe(202);
    released();
  });

  test('the handler does not throw when the runtime misbehaves', async () => {
    const { response } = await handle(
      post(JSON.stringify({ choice: 'granted', consent_version: 2 })),
      {
        waitUntil: () => {
          throw new Error('runtime is having a bad day');
        }
      }
    );
    expect(response.status).toBe(202);
  });
});

test.describe('anonymous consent counter — the stored record is a counter and nothing else', () => {
  test('a first answer creates the key at 1', async () => {
    const store = fakeStore();
    await recordDecision(
      { day: '2026-09-15', choice: 'declined', consentVersion: 2 },
      store as never
    );
    expect(store.entries.get('anonymous-consent/2026-09-15/2/declined')!.value).toBe(
      '1'
    );
  });

  test('repeated answers increment the same key', async () => {
    const store = fakeStore();
    const count = { day: '2026-09-15', choice: 'granted', consentVersion: 2 };
    for (let i = 0; i < 25; i += 1) {
      await recordDecision(count, store as never);
    }
    expect(store.entries.get('anonymous-consent/2026-09-15/2/granted')!.value).toBe(
      '25'
    );
  });

  test('two answers from one visitor are indistinguishable from one answer each from two', async () => {
    const oneVisitorTwice = fakeStore();
    const twoVisitorsOnce = fakeStore();
    const count = { day: '2026-09-15', choice: 'granted', consentVersion: 2 };
    await recordDecision(count, oneVisitorTwice as never);
    await recordDecision(count, oneVisitorTwice as never);
    await recordDecision(count, twoVisitorsOnce as never);
    await recordDecision(count, twoVisitorsOnce as never);
    expect(everythingWritten(oneVisitorTwice)).toBe(
      everythingWritten(twoVisitorsOnce)
    );
  });

  test('a corrupted value restarts the count rather than throwing', async () => {
    const store = fakeStore();
    await store.set('anonymous-consent/2026-09-15/2/granted', 'not-a-number');
    await recordDecision(
      { day: '2026-09-15', choice: 'granted', consentVersion: 2 },
      store as never
    );
    expect(store.entries.get('anonymous-consent/2026-09-15/2/granted')!.value).toBe(
      '1'
    );
  });

  test('a lost compare-and-swap race loses a count, never invents one', async () => {
    const store = fakeStore();
    const key = 'anonymous-consent/2026-09-15/2/granted';
    await store.set(key, '7');
    const contended = {
      async getWithMetadata(k: string) {
        return store.getWithMetadata(k);
      },
      async set() {
        return { modified: false };
      }
    };
    const landed = await recordDecision(
      { day: '2026-09-15', choice: 'granted', consentVersion: 2 },
      contended as never
    );
    expect(landed).toBe(false);
    expect(store.entries.get(key)!.value).toBe('7');
  });

  test('a store that returns no ETag still counts past 1', async () => {
    const entries = new Map<string, string>();
    const noEtagStore = {
      async getWithMetadata(key: string) {
        const found = entries.get(key);
        if (found === undefined) return null;
        return { data: found, metadata: {} };
      },
      async set(
        key: string,
        value: string,
        options?: { onlyIfNew?: boolean }
      ) {
        if (options?.onlyIfNew === true && entries.has(key)) {
          return { modified: false };
        }
        entries.set(key, value);
        return { modified: true };
      }
    };
    const count = { day: '2026-09-15', choice: 'granted', consentVersion: 2 };
    for (let i = 0; i < 4; i += 1) {
      await recordDecision(count, noEtagStore as never);
    }
    expect(entries.get('anonymous-consent/2026-09-15/2/granted')).toBe('4');
  });

  test('the store is named and pinned to eu-central-1, and is its own store', () => {
    expect(ANONYMOUS_CONSENT_STORE_NAME).toBe('example-consent-counter');
    expect(ANONYMOUS_CONSENT_STORE_REGION).toBe('eu-central-1');
    expect(ANONYMOUS_CONSENT_STORE_NAME).not.toBe('example-arrival-counter');
  });
});

test.describe('anonymous consent counter — the abuse bound', () => {
  test('a bucket stops counting at the ceiling rather than growing forever', async () => {
    const store = fakeStore();
    const key = 'anonymous-consent/2026-09-15/2/granted';
    await store.set(key, String(MAX_DAILY_COUNT - 1));
    const count = { day: '2026-09-15', choice: 'granted', consentVersion: 2 };

    expect(await recordDecision(count, store as never)).toBe(true);
    expect(store.entries.get(key)!.value).toBe(String(MAX_DAILY_COUNT));

    expect(await recordDecision(count, store as never)).toBe(false);
    expect(store.entries.get(key)!.value).toBe(String(MAX_DAILY_COUNT));
  });

  test('the ceiling is far above any real day and still finite', () => {
    expect(MAX_DAILY_COUNT).toBeGreaterThan(10000);
    expect(Number.isSafeInteger(MAX_DAILY_COUNT)).toBe(true);
  });

  test('no crafted value can create a key, and the whole key space is finite', () => {
    const minted = new Set<string>();
    for (let i = 0; i < 500; i += 1) {
      const parsed = parseDecisionBody(
        JSON.stringify({
          choice: `granted${'x'.repeat((i % 50) + 1)}`,
          consent_version: (i % MAX_CONSENT_VERSION) + 1
        })
      );
      if ('body' in parsed) {
        minted.add(
          counterKey({
            day: '2026-09-15',
            choice: parsed.body.choice,
            consentVersion: parsed.body.consentVersion
          })
        );
      }
    }
    expect(Array.from(minted)).toEqual([]);

    const reachable = new Set<string>();
    for (let version = -50; version < 500; version += 1) {
      for (const choice of ['granted', 'declined', 'other', '']) {
        const parsed = parseDecisionBody(
          JSON.stringify({ choice, consent_version: version })
        );
        if ('body' in parsed) {
          reachable.add(
            counterKey({
              day: '2026-09-15',
              choice: parsed.body.choice,
              consentVersion: parsed.body.consentVersion
            })
          );
        }
      }
    }
    expect(reachable.size).toBe(2 * MAX_CONSENT_VERSION);
  });

  test('the counter can be inflated but never decremented or reset', async () => {
    const store = fakeStore();
    const key = 'anonymous-consent/2026-09-15/2/granted';
    await store.set(key, '9');
    for (let i = 0; i < 20; i += 1) {
      await recordDecision(
        { day: '2026-09-15', choice: 'granted', consentVersion: 2 },
        store as never
      );
    }
    for (const write of store.writes) {
      expect(Number(write.value)).toBeGreaterThan(0);
    }
    expect(Number(store.entries.get(key)!.value)).toBe(29);
  });
});

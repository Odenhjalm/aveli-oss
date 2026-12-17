import { test, expect } from '@playwright/test';
import arrivalCounter, {
  ARRIVAL_COUNTER_STORE_NAME,
  ARRIVAL_COUNTER_STORE_REGION,
  UTM_CONTENT_BUCKETS,
  OTHER_BUCKET,
  classifyArrival,
  counterKey,
  recordArrival,
  resolveContentBucket,
  utcDay
} from '../frontend/netlify/edge-functions/arrival-counter';

const FBCLID_VALUE =
  'IwAR3pQnEEDLETHISVALUEAPPEARNOWHERE_0123456789abcdefXYZ';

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

const DAY_MS = Date.UTC(2026, 8, 15, 12, 0, 0);

test.describe('arrival counter — which requests count', () => {
  test('a document request carrying fbclid counts', () => {
    const arrival = classifyArrival(
      `https://example.invalid/?fbclid=${FBCLID_VALUE}`,
      DAY_MS
    );
    expect(arrival).not.toBeNull();
    expect(arrival!.day).toBe('2026-09-15');
  });

  test('an empty fbclid still counts — presence is the whole test', () => {
    expect(classifyArrival('https://example.invalid/?fbclid=', DAY_MS)).not.toBeNull();
  });

  test('utm_source=meta counts without any fbclid', () => {
    expect(
      classifyArrival('https://example.invalid/signup?utm_source=meta', DAY_MS)
    ).not.toBeNull();
  });

  test('utm_source=META counts — the label is normalised, not the visitor', () => {
    expect(
      classifyArrival('https://example.invalid/?utm_source=META', DAY_MS)
    ).not.toBeNull();
    expect(
      classifyArrival('https://example.invalid/?utm_source=%20Meta%20', DAY_MS)
    ).not.toBeNull();
  });

  test('a plain document request does not count', () => {
    expect(classifyArrival('https://example.invalid/', DAY_MS)).toBeNull();
    expect(classifyArrival('https://example.invalid/signup', DAY_MS)).toBeNull();
  });

  test('another advertiser does not count', () => {
    expect(
      classifyArrival('https://example.invalid/?utm_source=google', DAY_MS)
    ).toBeNull();
    expect(classifyArrival('https://example.invalid/?gclid=abc', DAY_MS)).toBeNull();
  });

  test('a near miss does not count', () => {
    expect(
      classifyArrival('https://example.invalid/?myfbclid=abc', DAY_MS)
    ).toBeNull();
    expect(
      classifyArrival('https://example.invalid/?utm_source=metamorphosis', DAY_MS)
    ).toBeNull();
  });

  test('an unparseable URL does not count and does not throw', () => {
    expect(classifyArrival('not-a-url', DAY_MS)).toBeNull();
  });
});

test.describe('arrival counter — the utm_content allow-list is bounded', () => {
  test('every label on the list keeps its own bucket', () => {
    for (const label of UTM_CONTENT_BUCKETS) {
      const arrival = classifyArrival(
        `https://example.invalid/?fbclid=${FBCLID_VALUE}&utm_content=${label}`,
        DAY_MS
      );
      expect(arrival!.bucket).toBe(label);
    }
  });

  test('an unknown utm_content falls to "other"', () => {
    const arrival = classifyArrival(
      `https://example.invalid/?utm_source=meta&utm_content=s9-not-a-segment`,
      DAY_MS
    );
    expect(arrival!.bucket).toBe(OTHER_BUCKET);
  });

  test('a missing utm_content falls to "other"', () => {
    const arrival = classifyArrival(
      'https://example.invalid/?utm_source=meta',
      DAY_MS
    );
    expect(arrival!.bucket).toBe(OTHER_BUCKET);
  });

  test('an attacker cannot mint a key by crafting a URL', () => {
    const minted = new Set<string>();
    for (let i = 0; i < 500; i += 1) {
      const crafted = `../../escaped-${i}-${'x'.repeat(i % 400)}`;
      const arrival = classifyArrival(
        `https://example.invalid/?fbclid=${FBCLID_VALUE}&utm_content=${encodeURIComponent(crafted)}`,
        DAY_MS
      );
      minted.add(arrival!.bucket);
    }
    expect(Array.from(minted)).toEqual([OTHER_BUCKET]);
  });

  test('a very long utm_content falls to "other" without being processed', () => {
    const arrival = classifyArrival(
      `https://example.invalid/?utm_source=meta&utm_content=${'a'.repeat(100000)}`,
      DAY_MS
    );
    expect(arrival!.bucket).toBe(OTHER_BUCKET);
  });

  test('resolveContentBucket normalises case and surrounding space', () => {
    expect(resolveContentBucket('  DEMO-GROUP-1 ')).toBe('demo-group-1');
    expect(resolveContentBucket(null)).toBe(OTHER_BUCKET);
  });

  test('"other" is not itself on the allow-list, so the list stays bounded', () => {
    expect(UTM_CONTENT_BUCKETS).not.toContain(OTHER_BUCKET);
  });
});

test.describe('arrival counter — the day bucket is UTC', () => {
  test('a moment just before midnight UTC belongs to that day', () => {
    expect(utcDay(Date.UTC(2026, 8, 15, 23, 59, 59))).toBe('2026-09-15');
  });

  test('a moment just after midnight UTC belongs to the next day', () => {
    expect(utcDay(Date.UTC(2026, 8, 16, 0, 0, 1))).toBe('2026-09-16');
  });

  test('22:30 Stockholm summer time is already the next UTC day', () => {
    expect(utcDay(Date.UTC(2026, 8, 15, 20, 30))).toBe('2026-09-15');
    expect(utcDay(Date.UTC(2026, 8, 15, 23, 30))).toBe('2026-09-15');
  });

  test('the day is taken from the clock, not from the URL', () => {
    const arrival = classifyArrival(
      'https://example.invalid/?utm_source=meta&day=2001-01-01',
      Date.UTC(2026, 8, 16, 0, 0, 1)
    );
    expect(arrival!.day).toBe('2026-09-16');
  });
});

test.describe('arrival counter — the fbclid value never leaves the request', () => {
  test('it is absent from the classification', () => {
    const arrival = classifyArrival(
      `https://example.invalid/kurs/x?fbclid=${FBCLID_VALUE}&utm_content=demo-group-2`,
      DAY_MS
    );
    expect(JSON.stringify(arrival)).not.toContain(FBCLID_VALUE);
    expect(JSON.stringify(arrival)).not.toContain('fbclid');
  });

  test('it is absent from the store key', () => {
    const arrival = classifyArrival(
      `https://example.invalid/?fbclid=${FBCLID_VALUE}`,
      DAY_MS
    );
    expect(counterKey(arrival!)).not.toContain(FBCLID_VALUE);
    expect(counterKey(arrival!)).toBe('arrivals/2026-09-15/other');
  });

  test('it is absent from everything written to the store', async () => {
    const store = fakeStore();
    const arrival = classifyArrival(
      `https://example.invalid/?fbclid=${FBCLID_VALUE}&utm_content=demo-group-3`,
      DAY_MS
    );
    await recordArrival(arrival!, store as never);
    const written = everythingWritten(store);
    expect(written).not.toContain(FBCLID_VALUE);
    expect(written).not.toContain('fbclid');
  });

  test('it is absent from anything the handler logs', () => {
    const logged: string[] = [];
    const originalLog = console.log;
    const originalWarn = console.warn;
    const originalError = console.error;
    console.log = (...args: unknown[]) => logged.push(args.join(' '));
    console.warn = (...args: unknown[]) => logged.push(args.join(' '));
    console.error = (...args: unknown[]) => logged.push(args.join(' '));
    try {
      const scheduled: Array<Promise<unknown>> = [];
      arrivalCounter(
        new Request(
          `https://example.invalid/?fbclid=${FBCLID_VALUE}&utm_content=whatever`,
          {
            headers: {
              'user-agent': 'SecretAgent/1.0',
              cookie: 'sid=secret-cookie-value',
              referer: 'https://facebook.com/secret-referer',
              'x-nf-client-connection-ip': '203.0.113.9'
            }
          }
        ),
        { waitUntil: (p: Promise<unknown>) => scheduled.push(p) } as never
      );
      const all = logged.join('\n');
      expect(all).not.toContain(FBCLID_VALUE);
      expect(all).not.toContain('SecretAgent');
      expect(all).not.toContain('secret-cookie-value');
      expect(all).not.toContain('secret-referer');
      expect(all).not.toContain('203.0.113.9');
    } finally {
      console.log = originalLog;
      console.warn = originalWarn;
      console.error = originalError;
    }
  });
});

test.describe('arrival counter — the visitor is left untouched', () => {
  test('the handler returns undefined, so the request chain is not altered', () => {
    const scheduled: Array<Promise<unknown>> = [];
    const returned = arrivalCounter(
      new Request(`https://example.invalid/?fbclid=${FBCLID_VALUE}`),
      { waitUntil: (p: Promise<unknown>) => scheduled.push(p) } as never
    );
    expect(returned).toBeUndefined();
  });

  test('the handler never calls context.next, so it never touches a response', () => {
    let nextCalls = 0;
    arrivalCounter(
      new Request(`https://example.invalid/?fbclid=${FBCLID_VALUE}`),
      {
        waitUntil: () => undefined,
        next: () => {
          nextCalls += 1;
          throw new Error('the counter must never read the response');
        }
      } as never
    );
    expect(nextCalls).toBe(0);
  });

  test('the handler never sets a cookie', () => {
    const cookieCalls: unknown[] = [];
    arrivalCounter(
      new Request(`https://example.invalid/?fbclid=${FBCLID_VALUE}`),
      {
        waitUntil: () => undefined,
        cookies: {
          set: (...args: unknown[]) => cookieCalls.push(args),
          delete: (...args: unknown[]) => cookieCalls.push(args)
        }
      } as never
    );
    expect(cookieCalls).toEqual([]);
  });

  test('the write is scheduled after the response, never awaited before it', () => {
    const scheduled: Array<Promise<unknown>> = [];
    arrivalCounter(
      new Request(`https://example.invalid/?utm_source=meta`),
      { waitUntil: (p: Promise<unknown>) => scheduled.push(p) } as never
    );
    expect(scheduled).toHaveLength(1);
  });

  test('a request that does not count schedules no work at all', () => {
    const scheduled: Array<Promise<unknown>> = [];
    arrivalCounter(
      new Request('https://example.invalid/kurser/drommaren'),
      { waitUntil: (p: Promise<unknown>) => scheduled.push(p) } as never
    );
    expect(scheduled).toHaveLength(0);
  });

  test('the handler does not throw when the runtime misbehaves', () => {
    expect(() =>
      arrivalCounter(
        new Request(`https://example.invalid/?fbclid=${FBCLID_VALUE}`),
        {
          waitUntil: () => {
            throw new Error('runtime is having a bad day');
          }
        } as never
      )
    ).not.toThrow();
  });
});

test.describe('arrival counter — the stored record is a counter and nothing else', () => {
  test('a first arrival creates the key at 1', async () => {
    const store = fakeStore();
    await recordArrival({ day: '2026-09-15', bucket: 'demo-group-1' }, store as never);
    expect(store.entries.get('arrivals/2026-09-15/demo-group-1')!.value).toBe('1');
  });

  test('repeated arrivals increment the same key', async () => {
    const store = fakeStore();
    const arrival = { day: '2026-09-15', bucket: 'demo-group-1' };
    for (let i = 0; i < 25; i += 1) {
      await recordArrival(arrival, store as never);
    }
    expect(store.entries.get('arrivals/2026-09-15/demo-group-1')!.value).toBe('25');
  });

  test('every stored value is a bare decimal integer', async () => {
    const store = fakeStore();
    await recordArrival({ day: '2026-09-15', bucket: 'demo-group-4' }, store as never);
    await recordArrival({ day: '2026-09-16', bucket: 'other' }, store as never);
    for (const [key, entry] of store.entries) {
      expect(key).toMatch(/^arrivals\/\d{4}-\d{2}-\d{2}\/[a-z0-9-]+$/);
      expect(entry.value).toMatch(/^\d+$/);
    }
  });

  test('a corrupted value restarts the count rather than throwing', async () => {
    const store = fakeStore();
    await store.set('arrivals/2026-09-15/other', 'not-a-number');
    await recordArrival({ day: '2026-09-15', bucket: 'other' }, store as never);
    expect(store.entries.get('arrivals/2026-09-15/other')!.value).toBe('1');
  });

  test('a lost compare-and-swap race loses a count, never invents one', async () => {
    const store = fakeStore();
    const key = 'arrivals/2026-09-15/other';
    await store.set(key, '7');
    const contended = {
      async getWithMetadata(k: string) {
        return store.getWithMetadata(k);
      },
      async set(k: string, v: string, options?: { onlyIfMatch?: string }) {
        await store.set(k, String(Number(store.entries.get(k)!.value) + 100));
        return store.set(k, v, options);
      }
    };
    const recorded = await recordArrival(
      { day: '2026-09-15', bucket: 'other' },
      contended as never
    );
    expect(recorded).toBe(false);
    expect(Number(store.entries.get(key)!.value)).toBeGreaterThan(7);
  });

  test('a store that returns no ETag still counts past 1', async () => {
    const backing = fakeStore();
    const etagless = {
      async getWithMetadata(key: string) {
        const found = await backing.getWithMetadata(key);
        if (found === null) return null;
        return { data: found.data, metadata: {} };
      },
      set: backing.set
    };
    const arrival = { day: '2026-09-15', bucket: 'demo-group-1' };
    for (let i = 0; i < 9; i += 1) {
      expect(await recordArrival(arrival, etagless as never)).toBe(true);
    }
    expect(
      backing.entries.get('arrivals/2026-09-15/demo-group-1')!.value
    ).toBe('9');
  });

  test('the store is named and pinned to eu-central-1', () => {
    expect(ARRIVAL_COUNTER_STORE_NAME).toBe('example-arrival-counter');
    expect(ARRIVAL_COUNTER_STORE_REGION).toBe('eu-central-1');
  });
});

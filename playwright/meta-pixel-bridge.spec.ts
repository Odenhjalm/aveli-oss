import { test, expect, type BrowserContext, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// Exercise the inline pixel bridge using a local event queue. The simulated
// tag does not create click cookies during initialization. This lets the test
// observe the bridge's own handling of query parameters before navigation.

// `__dirname`, not `import.meta.url`: Playwright transpiles a spec to CJS,
// where the latter is not defined.
const indexHtmlPath = resolve(__dirname, '../frontend/web/index.html');
const ORIGIN = 'https://app.aveli.test';
const PIXEL_ID = '1000000000000001';

/** The bridge exactly as it ships. */
function bridgeSource(): string {
  const lines = readFileSync(indexHtmlPath, 'utf8').split('\n');
  let start = -1;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() === '<script id="aveli-pixel">') start = i;
  }
  if (start < 0) throw new Error('no <script> block found in index.html');
  let end = -1;
  for (let i = start; i < lines.length; i++) {
    if (lines[i].trim() === '</script>') {
      end = i;
      break;
    }
  }
  if (end < 0) throw new Error('unterminated <script> block in index.html');
  const source = lines.slice(start + 1, end).join('\n');
  if (!source.includes('window.__AVELI_PIXEL')) {
    throw new Error('the selected script does not contain the pixel bridge');
  }
  return source;
}

const FBEVENTS_STUB = `
(function () {
  window.__FB_RECORD = { calls: [], configuredAt: null };

  function process(args) {
    var call = Array.prototype.slice.call(args);
    window.__FB_RECORD.calls.push({
      args: call.map(function (a) {
        return typeof a === 'object' && a !== null
          ? JSON.parse(JSON.stringify(a))
          : a;
      }),
      // Meta's \`dl\` autofield is the visible URL at the moment the call is
      // processed, so recording it here is recording \`dl\`.
      dl: window.location.href,
    });
  }

  var fbq = window.fbq;
  if (!fbq) return;
  fbq.callMethod = function () { process(arguments); };
  var queued = fbq.queue || [];
  for (var i = 0; i < queued.length; i++) process(queued[i]);
  fbq.queue = [];

  // The config hop. Cookie behaviour waits on it, which is why the real tag
  // cannot read a URL the bridge has already washed.
  setTimeout(function () {
    document.cookie = '_fbp=fb.1.1757700000000.1234567890; path=/';
    window.__FB_RECORD.configuredAt = window.location.href;
  }, 0);
})();
`;

type FbCall = { args: unknown[]; dl: string };
type FbRecord = { calls: FbCall[]; configuredAt: string | null };

declare global {
  interface Window {
    __FB_RECORD: FbRecord;
    __AVELI_PIXEL: {
      load: (pixelId: string) => void;
      track: (
        eventName: string,
        params: Record<string, unknown>,
        eventId?: string
      ) => string;
      flush: () => void;
      loaded: () => boolean;
      clickIds: () => { fbp: string; fbc: string | null } | null;
      revoke: () => void;
    };
  }
}

function harnessHtml(source: string): string {
  return `<!doctype html><html><head><meta charset="utf-8"><title>bridge harness</title></head><body>
<script>
${source}
</script>
</body></html>`;
}

type Rig = {
  page: Page;
  context: BrowserContext;
  /** Lets the held fbevents.js response through. */
  releaseTag: () => void;
  /** Requests to hosts other than the harness origin, with their Referer. */
  external: Array<{ url: string; referer: string }>;
};

async function rig(
  context: BrowserContext,
  { holdTag = false }: { holdTag?: boolean } = {}
): Promise<Rig> {
  const source = bridgeSource();
  const page = await context.newPage();
  const external: Rig['external'] = [];
  let releaseTag = () => {};
  const held = new Promise<void>((r) => {
    releaseTag = r;
  });

  page.on('request', (request) => {
    if (request.url().startsWith(ORIGIN)) return;
    external.push({
      url: request.url(),
      referer: request.headers().referer ?? '(none)',
    });
  });
  await page.route(`${ORIGIN}/**`, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/html; charset=utf-8',
      body: harnessHtml(source),
    })
  );
  await page.route('**/connect.facebook.net/**', async (route) => {
    if (holdTag) await held;
    await route.fulfill({
      status: 200,
      contentType: 'application/javascript; charset=utf-8',
      body: FBEVENTS_STUB,
    });
  });
  return { page, context, releaseTag, external };
}

/** Loads the pixel — the only call that happens after an explicit grant. */
const load = (page: Page) =>
  page.evaluate((id) => window.__AVELI_PIXEL.load(id), PIXEL_ID);

/** Waits for the stubbed tag to finish its config hop. */
const settle = (page: Page) =>
  page.waitForFunction(
    () => window.__FB_RECORD && window.__FB_RECORD.configuredAt !== null,
    null,
    { timeout: 10_000 }
  );

/** A client-side navigation, reported to the bridge the way the router does. */
const navigate = (page: Page, to: string) =>
  page.evaluate((target) => {
    window.history.pushState(null, '', target);
    window.__AVELI_PIXEL.flush();
  }, to);

const record = (page: Page) => page.evaluate(() => window.__FB_RECORD);
const tracks = (r: FbRecord) => r.calls.filter((c) => c.args[0] === 'track');
const names = (r: FbRecord) => tracks(r).map((c) => c.args[1] as string);

async function cookie(context: BrowserContext, name: string) {
  const found = (await context.cookies()).find((c) => c.name === name);
  return found ? found.value : null;
}

test.describe('the click id', () => {
  test('is minted by the bridge, before its own wash runs', async ({
    context,
  }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?fbclid=IwZXh0bgNhZW0TEST123#/landing`);
    await load(page);
    await settle(page);

    // `_fbc` is what Meta attributes an AD CLICK by. Without it a conversion
    // can be tied to a browser and never to the click that was paid for.
    expect(await cookie(context, '_fbc')).toMatch(
      /^fb\.1\.\d{13}\.IwZXh0bgNhZW0TEST123$/
    );
    // And the address bar is washed all the same.
    expect(await page.evaluate(() => window.location.href)).toBe(
      `${ORIGIN}/#/landing`
    );

    const r = await record(page);
    expect(names(r)).toEqual(['PageView']);
    expect(tracks(r)[0].dl).not.toContain('fbclid');
    // The tag never saw the click id. Only the bridge did — which is the
    // whole finding this guard exists to hold in place.
    expect(r.configuredAt).not.toContain('fbclid');
  });

  test('reaches the Conversions API twin through clickIds()', async ({
    context,
  }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?fbclid=TWIN1#/landing`);
    await load(page);
    await settle(page);

    const ids = await page.evaluate(() => window.__AVELI_PIXEL.clickIds());
    expect(ids?.fbp).toBe('fb.1.1757700000000.1234567890');
    expect(ids?.fbc).toBe(await cookie(context, '_fbc'));
    expect(Object.keys(ids ?? {}).sort()).toEqual(['fbc', 'fbp']);
  });

  test('a reload of the same click is not a second click', async ({
    context,
  }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?fbclid=SAMECLICK#/landing`);
    await load(page);
    await settle(page);
    const first = await cookie(context, '_fbc');

    await page.goto(`${ORIGIN}/?fbclid=SAMECLICK#/landing`);
    await load(page);
    await settle(page);

    // The creation time is when the CLICK happened, and Meta measures its
    // attribution window from it.
    expect(await cookie(context, '_fbc')).toBe(first);
  });

  test('a second, different click replaces the first', async ({ context }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?fbclid=FIRSTCLICK#/landing`);
    await load(page);
    await settle(page);

    await page.goto(`${ORIGIN}/?fbclid=SECONDCLICK#/landing`);
    await load(page);
    await settle(page);

    expect(await cookie(context, '_fbc')).toContain('.SECONDCLICK');
  });

  test('a crafted click id mints nothing at all', async ({ context }) => {
    const { page } = await rig(context);
    await page.goto(
      `${ORIGIN}/?fbclid=evil%3B%20domain%3Dattacker.test#/landing`
    );
    await load(page);
    await settle(page);

    // Refused rather than escaped: the value is never decoded, so a character
    // outside Meta's alphabet means the URL is not carrying what the code
    // thinks it is.
    expect(await cookie(context, '_fbc')).toBeNull();
  });

  test('no click id, no cookie', async ({ context }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/#/landing`);
    await load(page);
    await settle(page);

    expect(await cookie(context, '_fbc')).toBeNull();
    expect(await cookie(context, '_fbp')).not.toBeNull();
  });
});

test.describe('the held event', () => {
  test('a dirty URL holds the registration and the next route sends it', async ({
    context,
  }) => {
    // The flow a Meta click actually takes: land with `fbclid`, accept, sign
    // up from a route carrying `?redirect=`, then be routed onward. Before
    // why bought traffic could never be measured at the end that decides
    // whether the money bought anything.
    const { page } = await rig(context);
    await page.goto(
      `${ORIGIN}/?fbclid=FLOW1#/signup?redirect=%2Fcheckout%2Fmembership`
    );
    await load(page);
    await settle(page);

    expect(
      await page.evaluate(() =>
        window.__AVELI_PIXEL.track('CompleteRegistration', {}, 'evt-flow-1')
      )
    ).toBe('held');
    expect(tracks(await record(page))).toHaveLength(0);

    await navigate(page, '/#/checkout/membership');

    const r = await record(page);
    // The PageView held from load() goes first: the order the learner
    // performed them in.
    expect(names(r)).toEqual(['PageView', 'CompleteRegistration']);
    const reg = tracks(r)[1];
    expect((reg.args[3] as { eventID: string }).eventID).toBe('evt-flow-1');
    expect(reg.dl).not.toContain('fbclid');
    expect(reg.dl).not.toContain('redirect');
  });

  test('a settle on a dirty URL sends nothing and loses nothing', async ({
    context,
  }) => {
    // The queue used to be emptied BEFORE it was replayed, so a settle that
    // landed while the URL was dirty threw the whole queue away.
    const { page, releaseTag } = await rig(context, { holdTag: true });
    await page.goto(`${ORIGIN}/?offer_link=TOKEN9#/offers/1`);
    await load(page);
    const answer = await page.evaluate(() =>
      window.__AVELI_PIXEL.track('CompleteRegistration', {}, 'evt-survive')
    );
    expect(answer).toBe('held');

    releaseTag();
    await settle(page);
    expect(tracks(await record(page))).toHaveLength(0);

    await navigate(page, '/#/home');
    const r = await record(page);
    expect(names(r)).toEqual(['PageView', 'CompleteRegistration']);
    // And the fail-closed guarantee is intact: only its terminality was
    // removed. The share token reached Meta in nothing that was sent.
    expect(JSON.stringify(tracks(r))).not.toContain('TOKEN9');
  });

  test('a withdrawal empties the queue', async ({ context }) => {
    // The queue now outlives the moment it was filled, so a withdrawal that
    // only silenced fbq would let an event queued before it go out after it —
    // a leak the durable queue would otherwise have introduced.
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?offer_link=TOKEN8#/offers/2`);
    await load(page);
    await settle(page);
    await page.evaluate(() =>
      window.__AVELI_PIXEL.track('CompleteRegistration', {}, 'evt-revoked')
    );

    await page.evaluate(() => window.__AVELI_PIXEL.revoke());
    await navigate(page, '/#/home');

    expect(tracks(await record(page))).toHaveLength(0);
    await page.waitForTimeout(100);
    const left = (await context.cookies()).map((c) => c.name);
    expect(left).not.toContain('_fbp');
    expect(left).not.toContain('_fbc');
  });

  test('a full queue gives up a page view, never the registration', async ({
    context,
  }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?offer_link=TOKEN7#/offers/3`);
    await load(page);
    await settle(page);

    // Purchases are interleaved because consecutive PageViews collapse into
    // one — a queue of nothing but page views cannot grow, which is why this
    // defect could only ever be reached with a third event name in play.
    const answers = await page.evaluate(() => {
      const out: string[] = [];
      for (let i = 0; i < 4; i++) {
        out.push(window.__AVELI_PIXEL.track('PageView', {}));
        out.push(
          window.__AVELI_PIXEL.track(
            'Purchase',
            { value: 1, currency: 'sek' },
            `order-${i}`
          )
        );
      }
      out.push(
        window.__AVELI_PIXEL.track('CompleteRegistration', {}, 'evt-last')
      );
      return out;
    });

    // A page view comes round again at the next route change; a
    // CompleteRegistration is fired once in an account's life.
    expect(answers.at(-1)).toBe('held');

    await navigate(page, '/#/home');
    const sent = names(await record(page));
    expect(sent).toHaveLength(8);
    expect(sent.filter((n) => n === 'PageView')).toHaveLength(3);
    expect(sent.filter((n) => n === 'Purchase')).toHaveLength(4);
    expect(sent).toContain('CompleteRegistration');
  });

  test('a queue with nothing cheap left refuses, rather than lying', async ({
    context,
  }) => {
    // A silent acceptance here would be the worse bug: the caller would burn
    // its once-per-account id on an event that never existed. The app cannot
    // reach this state today — it sends three event names, two of them
    // guarded once-per-thing — and it is pinned because a fourth would.
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/?offer_link=TOKEN6#/offers/4`);
    await load(page);
    await settle(page);

    const answer = await page.evaluate(() => {
      for (let i = 0; i < 12; i++) {
        window.__AVELI_PIXEL.track('ViewContent', {}, `vc-${i}`);
      }
      return window.__AVELI_PIXEL.track('CompleteRegistration', {}, 'evt-no');
    });
    expect(answer).toBe('dropped');
  });
});

test.describe('the dispatch contract', () => {
  test('before load() nothing is taken — no queue without consent', async ({
    context,
  }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/#/landing`);

    expect(
      await page.evaluate(() =>
        window.__AVELI_PIXEL.track('CompleteRegistration', {}, 'evt-early')
      )
    ).toBe('dropped');
  });

  test('a clean URL after settle reports sent', async ({ context }) => {
    const { page } = await rig(context);
    await page.goto(`${ORIGIN}/#/landing`);
    await load(page);
    await settle(page);

    expect(
      await page.evaluate(() =>
        window.__AVELI_PIXEL.track(
          'Purchase',
          { value: 1, currency: 'sek' },
          'o1'
        )
      )
    ).toBe('sent');
  });
});

test.describe('what leaves the house', () => {
  test('only connect.facebook.net, and it learns only the origin', async ({
    context,
  }) => {
    const { page, external } = await rig(context);
    await page.goto(`${ORIGIN}/?fbclid=HOSTS1&utm_source=meta#/landing`);
    await load(page);
    await settle(page);
    await page.evaluate(() => window.__AVELI_PIXEL.flush());

    const hosts = [...new Set(external.map((r) => new URL(r.url).host))];
    expect(hosts).toEqual(['connect.facebook.net']);

    // The tag is appended while the address bar is still dirty — it has to
    // be, the wash cannot run until the tag settles — so the one thing that
    // could still carry the query to Meta is the Referer on that script
    // request. The browser default (`strict-origin-when-cross-origin`) sends
    // the origin alone cross-origin. The day someone adds a looser
    // `Referrer-Policy` to the document, this fails.
    for (const request of external) {
      expect(request.referer).toBe(`${ORIGIN}/`);
    }
  });
});

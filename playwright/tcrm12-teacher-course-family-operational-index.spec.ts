import { test, expect, chromium, firefox, webkit } from '@playwright/test';
import type { BrowserContext, BrowserType, Page } from '@playwright/test';
import { createServer, type Server } from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { synchronizeFlutterRoute } from './support/flutterSynchronization';

test.describe.configure({ mode: 'serial', timeout: 180_000 });

const buildRoot = path.resolve(
  process.env.AVELI_TCRM12_WEB_BUILD ??
    'frontend/build/tcrm12_browser_harness'
);
const indexSelector =
  '[flt-semantics-identifier="teacher-course-family-operational-index"]';
const itemSelector =
  '[flt-semantics-identifier="teacher-course-family-operational-item"]';

let server: Server;
let origin: string;
let activeScenario = 'success';
let projectionReadCount = 0;
const projectionRequests: Array<{
  scenario: string;
  status: number;
  requestId: string;
  authorization: string;
}> = [];

test.beforeAll(async () => {
  if (!fs.existsSync(path.join(buildRoot, 'index.html'))) {
    throw new Error(`TCRM.12 Flutter Web build is missing: ${buildRoot}`);
  }
  server = createServer((request, response) => {
    const requestUrl = new URL(request.url ?? '/', 'http://127.0.0.1');
    const requestPath = decodeURIComponent(requestUrl.pathname);
    if (requestPath === '/studio/course-family-operational-index') {
      projectionReadCount += 1;
      const requestId = String(request.headers['x-request-id'] ?? 'missing');
      const authorization = String(request.headers.authorization ?? 'missing');
      const failure =
        activeScenario === 'failure_then_success' && projectionReadCount === 1;
      const status = failure ? 503 : 200;
      const payload = failure
        ? { detail: 'synthetic_source_failure' }
        : projectionPayload(activeScenario, projectionReadCount);
      const encoded = JSON.stringify(payload);
      projectionRequests.push({
        scenario: activeScenario,
        status,
        requestId,
        authorization
      });
      response.statusCode = status;
      response.setHeader('content-type', 'application/json; charset=utf-8');
      response.setHeader('x-request-id', requestId);
      response.setHeader('x-aveli-backend-duration-ms', '1');
      response.setHeader(
        'x-aveli-payload-bytes',
        String(Buffer.byteLength(encoded))
      );
      response.end(encoded);
      return;
    }
    if (requestPath === '/' && requestUrl.searchParams.has('run')) {
      activeScenario = requestUrl.searchParams.get('run') ?? 'success';
      projectionReadCount = 0;
    }
    const relativePath = requestPath === '/' ? 'index.html' : requestPath.slice(1);
    const candidate = path.resolve(buildRoot, relativePath);
    if (!candidate.startsWith(`${buildRoot}${path.sep}`) || !fs.existsSync(candidate)) {
      response.statusCode = 404;
      response.end('not found');
      return;
    }
    response.setHeader('content-type', contentType(candidate));
    fs.createReadStream(candidate).pipe(response);
  });
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => resolve());
  });
  const address = server.address();
  if (!address || typeof address === 'string') {
    throw new Error('TCRM.12 static server did not bind a TCP port');
  }
  origin = `http://127.0.0.1:${address.port}`;
});

test.afterAll(async () => {
  if (!server) return;
  await new Promise<void>((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()));
  });
});

const engines: ReadonlyArray<[string, BrowserType]> = [
  ['chromium', chromium],
  ['firefox', firefox],
  ['webkit', webkit]
];

for (const [engineName, browserType] of engines) {
  test(`${engineName} preserves the complete Teacher Studio operational workflow`, async () => {
    const requestStart = projectionRequests.length;
    const browser = await browserType.launch({ headless: true });
    const scenarioContexts: BrowserContext[] = [];
    const pageErrors: string[] = [];
    const safeTcrmEvidence: string[] = [];
    const scenarioPage = async (
      scenario: string,
      viewport?: { width: number; height: number }
    ) => {
      const context = await browser.newContext({
        viewport: viewport ?? { width: 1280, height: 1800 },
        reducedMotion: 'reduce',
        serviceWorkers: 'block'
      });
      scenarioContexts.push(context);
      const page = await context.newPage();
      page.on('pageerror', (error) => pageErrors.push(error.message));
      page.on('console', (message) => {
        if (message.text().startsWith('[TCRM]')) {
          safeTcrmEvidence.push(message.text());
        }
      });
      await openScenario(page, scenario);
      return page;
    };

    try {
      let page = await scenarioPage('success');
      await expect(page.locator(itemSelector)).toHaveCount(3);
      const itemLabels = await page.locator(itemSelector).evaluateAll((items) =>
        items.map((item) => item.getAttribute('aria-label') ?? '')
      );
      expect(itemLabels[0]).toContain('Zulu Family');
      expect(itemLabels[0]).toContain('Aktivt klassrum');
      expect(itemLabels[1]).toContain('Alpha Family');
      expect(itemLabels[1]).toContain('Inget aktivt klassrum');
      expect(itemLabels[2]).toContain('Middle Family');
      await expect(button(page, 'Öppna klassrum')).toHaveCount(1);
      await expect(button(page, 'Aktivera klassrum')).toHaveCount(1);
      await button(page, 'Öppna klassrum').click();
      await expect(page).toHaveURL(/#\/studio\/classrooms\/classroom-alpha$/);
      await page.context().close();

      page = await scenarioPage('unavailable');
      await expect(page.locator(itemSelector)).toHaveCount(1);
      await expect(labelContaining(page, 'Unavailable Family')).toBeVisible();
      const unavailableLabel =
        (await labelContaining(page, 'Unavailable Family').getAttribute('aria-label')) ?? '';
      expect(unavailableLabel).toContain('Inte tillgängligt just nu');
      expect(unavailableLabel).toContain('Ingen åtgärd är tillgänglig.');
      await page.context().close();

      page = await scenarioPage('activation');
      await button(page, 'Aktivera klassrum').click();
      await expect(page).toHaveURL(/#\/studio\/classrooms\/activated-classroom$/);
      await page.context().close();

      page = await scenarioPage('refresh_transition');
      await expect(button(page, 'Aktivera klassrum')).toBeVisible();
      await button(page, 'Uppdatera klassrum').click();
      await expect(button(page, 'Öppna klassrum')).toBeVisible();
      await expect(button(page, 'Aktivera klassrum')).toHaveCount(0);
      await page.context().close();

      page = await scenarioPage('failure_then_success');
      await expect(labelContaining(page, 'Klassrummen kunde inte laddas.')).toBeVisible();
      await button(page, 'Försök igen').click();
      await expect(page.locator(itemSelector)).toHaveCount(3);
      await expect(labelContaining(page, 'Klassrummen kunde inte laddas.')).toHaveCount(0);
      await page.context().close();

      page = await scenarioPage('success', { width: 390, height: 844 });
      await expect(page.locator(itemSelector)).toHaveCount(3);
      const layout = await page.evaluate(() => ({
        viewportWidth: window.innerWidth,
        documentWidth: document.documentElement.scrollWidth,
        appRect: document
          .querySelector('flutter-view')
          ?.getBoundingClientRect().toJSON()
      }));
      expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
      expect(layout.appRect?.width ?? 0).toBeGreaterThan(0);
      expect(layout.appRect?.width ?? Infinity).toBeLessThanOrEqual(
        layout.viewportWidth
      );
      await page.context().close();

      expect(pageErrors).toEqual([]);
      expect(safeTcrmEvidence.length).toBeGreaterThan(0);
      const evidenceText = safeTcrmEvidence.join('\n');
      for (const forbidden of [
        'Zulu Family',
        'Alpha Family',
        'Middle Family',
        'family-alpha',
        'classroom-alpha',
        'activated-classroom',
        'synthetic source failure'
      ]) {
        expect(evidenceText).not.toContain(forbidden);
      }
      const engineRequests = projectionRequests.slice(requestStart);
      expect(engineRequests.length).toBeGreaterThanOrEqual(8);
      expect(
        engineRequests.every((request) => request.requestId !== 'missing')
      ).toBe(true);
      expect(
        engineRequests.every(
          (request) =>
            request.authorization === 'Bearer tcrm12-synthetic-access'
        )
      ).toBe(true);
      expect(
        engineRequests
          .filter((request) => request.scenario === 'refresh_transition')
          .map((request) => request.status)
      ).toEqual([200, 200]);
      expect(
        engineRequests
          .filter((request) => request.scenario === 'failure_then_success')
          .map((request) => request.status)
      ).toEqual([503, 200]);
    } finally {
      await Promise.all(
        scenarioContexts.map((context) => context.close().catch(() => undefined))
      );
      await browser.close();
    }
  });
}

function projectionPayload(scenario: string, readCount: number) {
  if (scenario === 'unavailable') return { items: [stateCItem()] };
  if (scenario === 'activation') return { items: [stateBItem()] };
  if (scenario === 'refresh_transition') {
    return { items: [readCount === 1 ? stateBItem() : stateAItem()] };
  }
  return {
    items: [
      {
        course_family_id: 'family-alpha',
        name: 'Zulu Family',
        course_count: 3,
        operational_state: 'existing_classroom',
        classroom_id: 'classroom-alpha',
        action: { type: 'open_classroom', classroom_id: 'classroom-alpha' }
      },
      {
        course_family_id: 'family-beta',
        name: 'Alpha Family',
        course_count: 1,
        operational_state: 'no_current_classroom',
        classroom_id: null,
        action: { type: 'activate_classroom', course_family_id: 'family-beta' }
      },
      {
        course_family_id: 'family-gamma',
        name: 'Middle Family',
        course_count: 0,
        operational_state: 'unavailable',
        classroom_id: null,
        action: null
      }
    ]
  };
}

function stateAItem() {
  return {
    course_family_id: 'family-transition',
    name: 'Transition Family',
    course_count: 2,
    operational_state: 'existing_classroom',
    classroom_id: 'classroom-transition',
    action: { type: 'open_classroom', classroom_id: 'classroom-transition' }
  };
}

function stateBItem() {
  return {
    course_family_id: 'family-transition',
    name: 'Transition Family',
    course_count: 2,
    operational_state: 'no_current_classroom',
    classroom_id: null,
    action: {
      type: 'activate_classroom',
      course_family_id: 'family-transition'
    }
  };
}

function stateCItem() {
  return {
    course_family_id: 'family-unavailable',
    name: 'Unavailable Family',
    course_count: 0,
    operational_state: 'unavailable',
    classroom_id: null,
    action: null
  };
}

async function openScenario(page: Page, scenario: string): Promise<void> {
  await page.goto(
    `${origin}/?run=${encodeURIComponent(scenario)}#/studio?scenario=${encodeURIComponent(scenario)}`
  );
  await expect(page).toHaveURL(new RegExp(`#\\/studio\\?scenario=${scenario}$`));
  await synchronizeFlutterRoute(page, {
    routeName: 'teacher_studio_course_family_operational_index',
    interactiveSelectors: [
      indexSelector,
      itemSelector,
      'flt-semantics[role="button"]'
    ],
    timeoutMs: 60_000
  });
}

function labelContaining(page: Page, name: string) {
  return page.locator(
    `flt-semantics[aria-label*=${JSON.stringify(name)}]`
  );
}

function button(page: Page, name: string) {
  return page.getByRole('button', { name, exact: true });
}

function contentType(filePath: string): string {
  switch (path.extname(filePath)) {
    case '.html':
      return 'text/html; charset=utf-8';
    case '.js':
      return 'text/javascript; charset=utf-8';
    case '.json':
      return 'application/json; charset=utf-8';
    case '.wasm':
      return 'application/wasm';
    case '.png':
      return 'image/png';
    case '.jpg':
    case '.jpeg':
      return 'image/jpeg';
    case '.svg':
      return 'image/svg+xml';
    case '.woff2':
      return 'font/woff2';
    default:
      return 'application/octet-stream';
  }
}

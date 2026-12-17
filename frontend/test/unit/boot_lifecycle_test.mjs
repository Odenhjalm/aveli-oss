import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(
  new URL('../../web/boot/aveli-boot.js', import.meta.url),
  'utf8',
);
const indexHtml = readFileSync(new URL('../../web/index.html', import.meta.url), 'utf8');
const indexBootSource = [...indexHtml.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)]
  .map((match) => match[1])
  .find((script) => script.includes('var BOOT_VERSION ='));
if (!indexBootSource) throw new Error('The real index.html bootstrap bridge was not found');

class Events {
  listeners = new Map();

  addEventListener(type, callback, options = {}) {
    const entries = this.listeners.get(type) ?? [];
    entries.push({ callback, once: options.once === true });
    this.listeners.set(type, entries);
  }

  removeEventListener(type, callback) {
    this.listeners.set(type, (this.listeners.get(type) ?? [])
      .filter((entry) => entry.callback !== callback));
  }

  emit(type) {
    for (const entry of [...(this.listeners.get(type) ?? [])]) {
      if (entry.once) this.removeEventListener(type, entry.callback);
      entry.callback({ type, target: this });
    }
  }
}

class Clock {
  now = 0;
  nextId = 1;
  timers = new Map();
  frames = new Map();

  setTimeout = (callback, delay = 0) => {
    const id = this.nextId++;
    this.timers.set(id, { callback, at: this.now + delay });
    return id;
  };

  clearTimeout = (id) => this.timers.delete(id);
  requestAnimationFrame = (callback) => {
    const id = this.nextId++;
    this.frames.set(id, callback);
    return id;
  };

  cancelAnimationFrame = (id) => this.frames.delete(id);

  advance(milliseconds) {
    const end = this.now + milliseconds;
    while (true) {
      const next = [...this.timers.entries()]
        .filter(([, timer]) => timer.at <= end)
        .sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      this.now = next[1].at;
      this.timers.delete(next[0]);
      next[1].callback();
    }
    this.now = end;
  }

  paint(at) {
    this.now = at;
    const callbacks = [...this.frames.values()];
    this.frames.clear();
    for (const callback of callbacks) callback(at);
  }
}

class Media extends Events {
  src = '';
  readyState = 0;
  position = 0;
  seeks = 0;
  get currentTime() { return this.position; }
  set currentTime(value) {
    this.seeks += 1;
    this.position = value;
    this.readyState = 1; // a seek can temporarily discard the displayed texture
  }
  plays = 0;
  paused = true;
  style = {};
  play() {
    this.paused = false;
    this.plays += 1;
    if (this.rejectPlay) return Promise.reject(new Error('autoplay blocked'));
    return Promise.resolve();
  }
  pause() { this.paused = true; }
  removeAttribute() { this.src = ''; }
  load() { this.readyState = 0; }
}

async function settle() {
  await new Promise((resolve) => setImmediate(resolve));
}

function memoryStorage() {
  const values = new Map();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  };
}

async function harness({
  dark = false, reduced = false, safe = false, rejectPlay = false,
  controller = 'early', hidden = false, serviceWorker, cacheStorage,
  sessionStorage = memoryStorage(),
} = {}) {
  const clock = new Clock();
  const video = Object.assign(new Media(), { rejectPlay });
  const shell = {
    dataset: { hidden: '0' }, removed: false,
    querySelector(selector) { return selector === 'video' ? video : null; },
    remove() { this.removed = true; },
  };
  const motion = Object.assign(new Events(), { matches: reduced });
  const appearance = Object.assign(new Events(), { matches: dark });
  const status = { textContent: '' };
  const retry = Object.assign(new Events(), { hidden: true });
  const scripts = [];
  const nodes = {
    'aveli-bootstrap-shell': shell, 'aveli-boot-status': status,
    'aveli-boot-retry': retry, 'aveli-boot-diag': { style: {} },
  };
  const document = Object.assign(new Events(), {
    baseURI: 'https://app.aveli.example/', hidden,
    getElementById: (id) => nodes[id],
    documentElement: { classList: { add() {}, remove() {} } },
    createElement: (tag) => tag === 'canvas'
      ? { getContext: () => safe ? null : { getExtension: () => null } } : {},
    body: { appendChild: (script) => scripts.push(script) },
  });
  const location = { search: '', reloads: 0, reload() { this.reloads += 1; } };
  const storage = { getItem: () => null, setItem() {} };
  const window = Object.assign(new Events(), {
    location, localStorage: storage, sessionStorage,
    ...(cacheStorage && { caches: cacheStorage }),
    crypto: { randomUUID: () => 'boot-test-id' },
    setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout,
    requestAnimationFrame: clock.requestAnimationFrame,
  });
  class BootDate extends Date { static now() { return clock.now; } }
  const context = vm.createContext({
    window, document, navigator: serviceWorker ? { serviceWorker } : {}, location,
    caches: cacheStorage, performance: { now: () => clock.now },
    localStorage: storage, sessionStorage, crypto: window.crypto,
    URL, URLSearchParams, Date: BootDate,
    console: { log() {}, info() {}, warn() {}, error() {} },
    matchMedia: (query) => query.includes('reduced-motion') ? motion : appearance,
    setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout,
    requestAnimationFrame: clock.requestAnimationFrame,
    cancelAnimationFrame: clock.cancelAnimationFrame,
  });
  const install = () => vm.runInContext(source, context, { filename: 'aveli-boot.js' });
  if (controller === 'early') install();
  vm.runInContext(indexBootSource, context, { filename: 'index.html:boot-bridge' });
  await settle();
  if (controller === 'late') install();
  return {
    clock, video, shell, motion, appearance, status, retry, scripts,
    document, location, window, install, boot: window.__AVELI_BOOT,
    frame(position, elapsed = 16) {
      video.position = position;
      video.readyState = 2;
      clock.advance(elapsed);
      clock.paint(clock.now);
    },
    frameworkReady() {
      this.boot.appReady({ boot_id: this.boot.boot_id, presentation_version: 2 });
    },
    bothReady() {
      this.frameworkReady();
      this.boot.contentReady();
    },
    paintHandoff() {
      clock.paint(clock.now + 16);
      clock.paint(clock.now + 16);
    },
  };
}

test('fast content still sees the forward reflection and rupture; texture survives the fade', async () => {
  const h = await harness({ dark: true });
  assert.equal(h.video.src, 'assets/assets/brand/aveli-boot-dark.mp4');
  assert.equal(h.video.plays, 1);
  h.bothReady();
  h.frame(0.03);
  assert.equal(h.shell.dataset.playing, '1');
  h.frame(1.15, 500);
  h.frame(2.19, 500);
  assert.equal(h.shell.dataset.hidden, '0');
  assert.equal(h.video.paused, false);
  h.frame(2.40);
  assert.equal(h.video.paused, true);
  h.clock.paint(h.clock.now + 16);
  assert.equal(h.shell.dataset.hidden, '0');
  h.clock.paint(h.clock.now + 16);
  assert.equal(h.shell.dataset.hidden, '1');
  assert.equal(h.shell.dataset.playing, '1');
  assert.match(h.video.src, /dark\.mp4$/);
  h.clock.advance(149);
  assert.equal(h.shell.removed, false);
  h.clock.advance(1);
  assert.equal(h.shell.removed, true);
  assert.equal(h.video.src, '');
  assert.equal(h.window.AveliBootSplash, undefined);
});

test('auth wait parks at 1.1s and breathes; one real content frame resumes the same film', async () => {
  const h = await harness();
  h.frameworkReady();
  h.frame(1.12);
  assert.equal(h.boot.state, 'app_ready');
  assert.equal(h.shell.dataset.holding, '1');
  assert.equal(h.video.currentTime, 1.12);
  assert.equal(h.video.seeks, 0, 'parking on the sampled frame cannot clear its texture');
  assert.equal(h.video.readyState, 2);
  const transform = h.video.style.transform;
  h.frame(1.12, 450);
  assert.notEqual(h.video.style.transform, transform);
  h.clock.advance(3000);
  assert.equal(h.video.plays, 1);
  assert.equal(h.video.paused, true);
  assert.equal(h.shell.dataset.hidden, '0');
  h.boot.contentReady();
  h.boot.contentReady();
  h.frameworkReady();
  assert.equal(h.video.plays, 2);
  assert.equal(h.video.currentTime, 1.12);
  assert.equal(h.video.seeks, 0);
  assert.equal(h.shell.dataset.holding, undefined);
  h.frame(2.41);
  h.paintHandoff();
  assert.equal(h.shell.dataset.hidden, '1');
  assert.equal(h.boot.events.filter((event) => event.type === 'app_ready').length, 1);
  assert.equal(h.boot.events.filter((event) => event.type === 'shell_hidden').length, 1);
});

test('content arriving before framework readiness is remembered without releasing auth early', async () => {
  const h = await harness();
  h.boot.contentReady();
  h.frame(1.11);
  assert.equal(h.video.paused, true);
  assert.equal(h.shell.dataset.hidden, '0');
  h.frameworkReady();
  assert.equal(h.video.paused, false);
  h.scripts[0].onload();
  await settle();
  assert.equal(h.boot.state, 'app_ready');
  h.frame(2.5);
  h.paintHandoff();
  assert.equal(h.shell.dataset.hidden, '1');
});

test('a stale or incompatible first-frame signal leaves Swedish recovery visible', async () => {
  for (const payload of [
    { boot_id: 'boot-test-id' },
    { boot_id: 'boot-test-id', presentation_version: 3 },
    { boot_id: 'different-document', presentation_version: 2 },
    undefined,
  ]) {
    const h = await harness();
    h.boot.contentReady();
    h.boot.appReady(payload);
    h.frameworkReady();
    h.scripts[0].onload();
    await settle();
    h.clock.advance(120000);
    assert.equal(h.boot.state, 'fatal');
    assert.match(h.status.textContent, /version/);
    assert.equal(h.retry.hidden, false);
    assert.equal(h.shell.dataset.hidden, '0');
    assert.equal(h.location.reloads, 0);
  }
});

test('a late frame during the catch-light never parks, rewinds, or replays', async () => {
  const h = await harness();
  h.frame(1.60);
  assert.equal(h.video.paused, false);
  assert.equal(h.video.seeks, 0);
  assert.equal(h.shell.dataset.holding, undefined);
  h.frame(2.8);
  h.video.emit('ended');
  assert.equal(h.shell.dataset.hidden, '0');
  h.bothReady();
  h.paintHandoff();
  assert.equal(h.video.plays, 1);
  assert.equal(h.video.currentTime, 2.8);
  assert.equal(h.video.seeks, 0);
  assert.equal(h.shell.dataset.hidden, '1');
});

for (const mode of ['reduced', 'safe', 'hidden']) {
  test(mode + ' uses the still and waits for both signals, with bounded paint handoff', async () => {
    const h = await harness({ [mode]: true });
    assert.equal(h.video.plays, 0);
    h.frameworkReady();
    h.clock.advance(3000);
    assert.equal(h.shell.dataset.hidden, '0');
    h.boot.contentReady();
    h.clock.advance(119);
    assert.equal(h.shell.dataset.hidden, '0');
    h.clock.advance(1);
    assert.equal(h.shell.dataset.hidden, '1');
  });
}

test('blocked autoplay or a failed decoder keep an accessible poster and can hand off', async () => {
  for (const rejectPlay of [true, false]) {
    const h = await harness({ rejectPlay });
    if (!rejectPlay) {
      h.frame(0.1);
      h.video.emit('error');
    }
    assert.equal(h.shell.dataset.playing, undefined);
    assert.equal(h.shell.dataset.presentationDone, '1');
    h.bothReady();
    h.paintHandoff();
    assert.equal(h.shell.dataset.hidden, '1');
  }
});

test('decoder that never produces its first frame cannot cover ready content indefinitely', async () => {
  const h = await harness();
  h.bothReady();
  h.clock.advance(999);
  assert.equal(h.shell.dataset.presentationDone, undefined);
  h.clock.advance(1);
  h.paintHandoff();
  assert.equal(h.shell.dataset.hidden, '1');
  assert.equal(h.shell.dataset.playing, undefined);
});

test('decoder progress earns the normal exit time even without playing/ended events', async () => {
  const h = await harness();
  h.bothReady();
  h.frame(0.80, 800);
  h.frame(1.62, 820);
  assert.equal(h.shell.dataset.hidden, '0');
  assert.equal(h.shell.dataset.presentationDone, undefined);
  h.frame(2.42, 800);
  h.paintHandoff();
  assert.equal(h.shell.dataset.hidden, '1');
});

test('a decoder stuck after earlier progress releases its last visible texture', async () => {
  const h = await harness();
  h.bothReady();
  h.frame(0.2, 200);
  h.clock.advance(800); // watchdog observed its last advance
  h.clock.advance(1000);
  h.paintHandoff();
  assert.equal(h.shell.dataset.hidden, '1');
  assert.equal(h.shell.dataset.playing, '1');
});

test('tiny continuing advances cannot extend exit beyond 5s after both ready signals', async () => {
  const h = await harness();
  h.frameworkReady();
  h.frame(1.12);
  h.clock.advance(9000);
  assert.equal(h.shell.dataset.hidden, '0', 'the auth hold has no decoder exit deadline');
  h.boot.contentReady();
  for (let step = 1; step <= 5; step += 1) h.frame(1.12 + step * 0.04, 900);
  h.clock.advance(499);
  assert.equal(h.shell.dataset.hidden, '0');
  h.clock.advance(1);
  assert.equal(h.shell.dataset.hidden, '1');
  assert.equal(h.shell.dataset.playing, '1');
  assert.match(h.video.src, /light\.mp4$/);
  h.clock.advance(150);
  assert.equal(h.shell.removed, true);
});

test('a late controller receives latched signals; a missing script has a bounded fallback', async () => {
  const late = await harness({ controller: 'none' });
  late.bothReady();
  late.clock.advance(600);
  late.install();
  assert.equal(late.video.plays, 1);
  late.frame(0.6, 600);
  assert.equal(late.shell.dataset.hidden, '0');
  late.frame(2.4, 800);
  late.paintHandoff();
  assert.equal(late.shell.dataset.hidden, '1');
  const missing = await harness({ controller: 'none' });
  missing.bothReady();
  missing.clock.advance(1120);
  assert.equal(missing.shell.dataset.hidden, '1');
  missing.install();
  assert.equal(missing.video.plays, 0);
});

test('pagehide, backgrounding, or a change in motion preference prevents any replay', async () => {
  for (const event of ['pagehide', 'visibilitychange', 'change']) {
    const h = await harness();
    h.frame(0.3);
    if (event === 'pagehide') h.window.emit(event);
    else if (event === 'visibilitychange') {
      h.document.hidden = true;
      h.document.emit(event);
    } else {
      h.motion.matches = true;
      h.motion.emit(event);
    }
    h.document.hidden = false;
    h.motion.matches = false;
    h.window.emit('pageshow');
    h.document.emit('visibilitychange');
    h.bothReady();
    assert.equal(h.video.plays, 1);
    h.paintHandoff();
    assert.equal(h.shell.dataset.hidden, '1');
  }
});

test('15s and 60s status remain available when Flutter is ready but auth holds the route', async () => {
  const h = await harness();
  h.frameworkReady();
  h.frame(1.1);
  h.clock.advance(15000);
  assert.match(h.status.textContent, /längre tid/);
  assert.equal(h.retry.hidden, true);
  assert.equal(h.shell.dataset.hidden, '0');
  h.clock.advance(45000);
  assert.match(h.status.textContent, /stannat/);
  assert.equal(h.retry.hidden, false);
  assert.equal(h.video.paused, true);
  h.retry.emit('click');
  assert.equal(h.location.reloads, 1);
  h.boot.contentReady();
  h.paintHandoff();
  assert.equal(h.shell.dataset.hidden, '1');
});

test('bootstrap failure preserves the fatal recovery action and never hides the shell', async () => {
  const h = await harness();
  h.scripts[0].onerror();
  await settle();
  assert.equal(h.boot.state, 'fatal');
  assert.match(h.status.textContent, /kunde inte starta/);
  assert.equal(h.retry.hidden, false);
  h.clock.advance(120000);
  assert.equal(h.shell.dataset.hidden, '0');
  assert.equal(h.location.reloads, 0);
  h.retry.emit('click');
  assert.equal(h.location.reloads, 1);
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; });
  return { promise, resolve, reject };
}

function legacyInstallation({ intercept, controlled = true } = {}) {
  const calls = [];
  let registered = true;
  function operation(name, normal) {
    calls.push(name);
    return intercept?.(name) ?? normal();
  }
  const registration = {
    unregister: () => operation('unregister', () => {
      registered = false;
      return Promise.resolve(true);
    }),
  };
  return {
    calls,
    serviceWorker: {
      controller: controlled ? {} : null,
      getRegistrations: () => operation('lookup', () => Promise.resolve(registered ? [registration] : [])),
    },
    cacheStorage: {
      keys: () => operation('keys', () => Promise.resolve(['flutter-app-cache'])),
      delete: () => operation('delete', () => Promise.resolve(true)),
    },
  };
}

function assertStopped(h) {
  assert.equal(h.boot.state, 'fatal');
  assert.equal(h.retry.hidden, false);
  assert.match(h.status.textContent, /Försök igen/i);
  assert.equal(h.shell.dataset.hidden, '0');
  assert.equal(h.location.reloads, 0);
  assert.equal(h.scripts.length, 0);
}

test('the startup monitor can run before any external parser-blocking script', () => {
  const beforeHost = indexHtml.slice(0, indexHtml.indexOf(indexBootSource));
  for (const [tag] of beforeHost.matchAll(/<script\b[^>]*\bsrc=[^>]+>/gi)) {
    assert.match(tag, /\b(defer|async)\b/);
  }
});

test('a clean cold start injects once and releases a painted destination', async () => {
  const h = await harness({
    serviceWorker: { controller: null, getRegistrations: async () => [] },
    sessionStorage: null, reduced: true,
  });
  assert.equal(h.scripts.length, 1);
  h.scripts[0].onload();
  await settle();
  h.frameworkReady();
  assert.equal(h.shell.dataset.hidden, '0');
  h.boot.contentReady();
  h.paintHandoff();
  h.clock.advance(120000);
  assert.equal(h.shell.removed, true);
  assert.equal(h.location.reloads, 0);
  assert.equal(h.boot.events.some((event) => event.type === 'boot_stalled'), false);
});

test('an installed PWA cleans up, reloads once, then verifies the next document', async () => {
  const installation = legacyInstallation();
  const sessionStorage = memoryStorage();
  const first = await harness({ ...installation, sessionStorage });
  assert.equal(first.scripts.length, 0);
  assert.equal(first.location.reloads, 1);
  assert.deepEqual([...installation.calls].sort(), ['delete', 'keys', 'lookup', 'unregister']);
  installation.serviceWorker.controller = null;
  const next = await harness({ ...installation, sessionStorage });
  assert.equal(installation.calls.filter((call) => call === 'lookup').length, 2);
  assert.equal(next.scripts.length, 1);
  assert.equal(next.location.reloads, 0);
});

for (const stage of ['lookup', 'unregister', 'keys', 'delete']) {
  test('a pending ' + stage + ' reaches recovery and late results have no effects', async () => {
    const pending = deferred();
    const installation = legacyInstallation({
      intercept: (name) => name === stage ? pending.promise : undefined,
    });
    const h = await harness(installation);
    assert.ok(installation.calls.includes(stage));
    h.clock.advance(15000);
    assert.equal(h.boot.events.filter((e) => e.type === 'boot_slow').length, 1);
    h.clock.advance(5000);
    await settle();
    assertStopped(h);
    const calls = [...installation.calls];
    const lateValues = {
      lookup: [{ unregister: () => assert.fail('late unregister') }],
      keys: ['flutter-app-cache'], delete: true, unregister: true,
    };
    pending.resolve(lateValues[stage]);
    await settle();
    h.bothReady();
    h.clock.advance(120000);
    assert.deepEqual(installation.calls, calls);
    assertStopped(h);
  });

  test('a rejected ' + stage + ' offers recovery immediately', async () => {
    const h = await harness(legacyInstallation({
      intercept: (name) => name === stage ? Promise.reject(new Error('unavailable')) : undefined,
    }));
    assertStopped(h);
    h.retry.emit('click');
    assert.equal(h.location.reloads, 1);
  });
}

test('a document left during cleanup cannot navigate on a late result or on return', async () => {
  const keys = deferred();
  const installation = legacyInstallation({ intercept: (name) => name === 'keys' ? keys.promise : undefined });
  const h = await harness(installation);
  h.window.emit('pagehide');
  h.window.emit('pageshow');
  keys.resolve(['flutter-app-cache']);
  await settle();
  assertStopped(h);
  assert.deepEqual(installation.calls, ['lookup', 'keys']);
});

test('the cleanup deadline is shared across operations, even when timers are throttled', async () => {
  const lookup = deferred();
  const unregister = deferred();
  const h = await harness({
    serviceWorker: { controller: {}, getRegistrations: () => lookup.promise },
  });
  h.clock.advance(14000);
  lookup.resolve([{ unregister: () => unregister.promise }]);
  await settle();
  h.clock.now = 20001; // async result gets a turn before the overdue timer
  unregister.resolve(true);
  await settle();
  assertStopped(h);
});

test('a leftover controller cannot be bypassed by an empty lookup or an old marker', async () => {
  const sessionStorage = memoryStorage();
  const serviceWorker = { controller: {}, getRegistrations: async () => [] };
  const first = await harness({ serviceWorker, sessionStorage });
  assert.equal(first.scripts.length, 0);
  assert.equal(first.location.reloads, 1);
  const next = await harness({ serviceWorker, sessionStorage });
  assertStopped(next);
  serviceWorker.controller = null;
  const clean = await harness({ serviceWorker, sessionStorage });
  assert.equal(clean.scripts.length, 1);
});

test('unavailable reload storage and unsuccessful cleanup require a manual retry', async () => {
  for (const sessionStorage of [
    null, { getItem: () => null, setItem() {} },
    { getItem: () => { throw new Error('denied'); } },
  ]) {
    assertStopped(await harness({ ...legacyInstallation(), sessionStorage }));
  }
  for (const failedStage of ['unregister', 'delete']) {
    assertStopped(await harness(legacyInstallation({
      intercept: (name) => name === failedStage ? Promise.resolve(false) : undefined,
    })));
  }
});

test('a pending bootstrap request is monitored from shell mount', async () => {
  const lookup = deferred();
  const h = await harness({ serviceWorker: { getRegistrations: () => lookup.promise } });
  h.clock.advance(10000);
  lookup.resolve([]);
  await settle();
  assert.equal(h.scripts.length, 1);
  h.clock.advance(5000);
  assert.equal(h.boot.events.filter((e) => e.type === 'boot_slow').length, 1);
  h.clock.advance(45000);
  assert.equal(h.boot.events.filter((e) => e.type === 'boot_stalled').length, 1);
  assert.equal(h.retry.hidden, false);
  assert.equal(h.shell.dataset.hidden, '0');
  h.scripts[0].onload();
  h.bothReady();
  h.paintHandoff();
  assert.equal(h.boot.state, 'fatal');
  assert.equal(h.shell.dataset.hidden, '0');
  assert.equal(h.location.reloads, 0);
});

test('late retirement-worker activation does not navigate open or uncontrolled tabs', async () => {
  const source = readFileSync(new URL('../../web/flutter_service_worker.js', import.meta.url), 'utf8');
  const handlers = {};
  const pending = deferred();
  let activation;
  let navigations = 0;
  let unregistered = false;
  vm.runInNewContext(source, {
    self: {
      addEventListener: (name, callback) => { handlers[name] = callback; },
      clients: {
        claim: async () => {},
        matchAll: async () => [{ navigate: () => { navigations += 1; } }],
      },
      registration: { unregister: async () => { unregistered = true; return true; } },
    },
    caches: { keys: () => pending.promise, delete: async () => true },
  });
  handlers.activate({ waitUntil: (work) => { activation = work; } });
  await settle();
  pending.resolve(['flutter-app-cache']);
  await activation;
  assert.equal(unregistered, true);
  assert.equal(navigations, 0);
});

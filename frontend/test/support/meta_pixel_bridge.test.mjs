import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../../web/index.html', import.meta.url), 'utf8');
const source = html.match(/<script id="aveli-pixel">([\s\S]*?)<\/script>/)[1];

function record(window) {
  if (!window.fbq) return [];
  return JSON.parse(JSON.stringify(Array.from(window.fbq.queue, args => Array.from(args))));
}

function boot({pathname = '/', search = '', hash = ''} = {}) {
  const location = {pathname, search, hash, hostname: 'app.example.invalid', protocol: 'https:'};
  const cookies = new Map();
  const appended = [];
  const document = {
    title: '',
    body: {appendChild(el) { appended.push(el); }},
    createElement(tag) { return {tag}; },
  };
  Object.defineProperty(document, 'cookie', {
    get() { return [...cookies].map(([k, v]) => `${k}=${v}`).join('; '); },
    set(value) {
      const [pair, ...attrs] = value.split(';');
      const eq = pair.indexOf('=');
      const name = pair.slice(0, eq).trim();
      if (attrs.some(a => a.includes('1970'))) cookies.delete(name);
      else cookies.set(name, pair.slice(eq + 1));
    },
  });
  const history = {
    replaceState(_state, _title, url) {
      const h = url.indexOf('#');
      const beforeHash = h >= 0 ? url.slice(0, h) : url;
      const q = beforeHash.indexOf('?');
      location.pathname = q >= 0 ? beforeHash.slice(0, q) : beforeHash;
      location.search = q >= 0 ? beforeHash.slice(q) : '';
      location.hash = h >= 0 ? url.slice(h) : '';
    },
  };
  const window = {location, history};
  vm.runInNewContext(source, {window, document});
  return {
    pixel: window.__AVELI_PIXEL,
    window,
    location,
    scripts: () => appended.filter(el => el.tag === 'script'),
    calls: () => record(window),
    tracks: () => record(window).filter(c => c[0] === 'track'),
    settle() { appended.find(el => el.tag === 'script').onload(); },
    go(hashRoute) { location.hash = hashRoute; },
  };
}

test('automatic events are off: autoConfig false immediately before init', () => {
  const b = boot();
  b.pixel.load('px-1');
  const calls = b.calls();
  const init = calls.findIndex(c => c[0] === 'init');
  assert.ok(init > 0);
  assert.deepEqual(calls[init - 1], ['set', 'autoConfig', false, 'px-1']);
  assert.deepEqual(calls[init], ['init', 'px-1']);
  assert.equal(calls.filter(c => c[0] === 'init').length, 1);
  assert.equal(b.window.fbq.disablePushState, true);
});

test('a grant after a revoke in the same page lifts the revoke', () => {
  const b = boot();
  b.pixel.load('px-1');
  b.settle();
  assert.equal(b.tracks().length, 1, 'the visit PageView');
  assert.equal(b.pixel.track('PageView', {}), 'sent');

  b.pixel.revoke();
  assert.deepEqual(b.calls().at(-1), ['consent', 'revoke']);
  assert.equal(b.pixel.loaded(), false);
  assert.equal(b.pixel.clickIds(), null);
  const beforeWithdrawnCall = b.calls().length;
  assert.equal(b.pixel.track('Purchase', {}, 'order-0'), 'dropped');
  assert.equal(b.calls().length, beforeWithdrawnCall);

  const beforeGrant = b.calls().length;
  b.pixel.load('px-1');
  const afterGrant = b.calls().slice(beforeGrant);
  assert.deepEqual(afterGrant[0], ['consent', 'grant']);
  assert.equal(afterGrant.filter(c => c[0] === 'init').length, 0);
  assert.equal(b.scripts().length, 1, 'the tag is not loaded twice');
  assert.equal(b.pixel.loaded(), true);
  assert.deepEqual(afterGrant.slice(1).map(c => c.slice(0, 2)), [['track', 'PageView']]);

  assert.equal(b.pixel.track('Purchase', {value: 99, currency: 'sek'}, 'order-1'), 'sent');
  const purchase = b.calls().at(-1);
  assert.equal(purchase[1], 'Purchase');
  assert.equal(purchase[3].eventID, 'order-1');
  const all = b.calls();
  assert.ok(all.findLastIndex(c => c[0] === 'consent' && c[1] === 'grant') <
    all.findLastIndex(c => c[1] === 'Purchase'));
});

test('a revoke before the tag settled is lifted in order by the next grant', () => {
  const b = boot();
  b.pixel.load('px-1');
  b.pixel.revoke();
  b.pixel.load('px-1');
  b.settle();
  const consent = b.calls().filter(c => c[0] === 'consent');
  assert.deepEqual(consent, [['consent', 'revoke'], ['consent', 'grant']]);
  assert.equal(b.pixel.track('PageView', {}), 'sent');
});

test('nothing leaves while the address bar shows a person id, a token or an admin surface', () => {
  const b = boot({hash: '#/messages/user-123'});
  b.pixel.load('px-1');
  b.settle();
  assert.equal(b.tracks().length, 0, 'no load-time PageView for this route, now or later');

  assert.equal(b.pixel.track('CompleteRegistration', {}, 'evt-1'), 'held');
  for (const route of [
    '#/messages/user-123',
    '#/invite/secret-token',
    '#/teacher/learners/learner-9/courses/course-1',
    '#/teacher/profile/teacher-4',
    '#/teacher',
    '#/studio/profile',
    '#/admin/users',
    '#/profile',
    '#/lesson/lesson-1',
    '#/diplom/AV-0001',
    '#/offers/',
    '#/offers/offer-1/checkout',
    '#/course/',
    '#/course/slug/extra',
  ]) {
    b.go(route);
    b.pixel.flush();
    assert.equal(b.tracks().length, 0, route);
  }

  b.go('#/home');
  b.pixel.flush();
  assert.deepEqual(b.tracks(), [['track', 'CompleteRegistration', {}, {eventID: 'evt-1'}]]);
});

test('a path-style token stays visible under the hash route and is refused', () => {
  const b = boot({pathname: '/invite/secret-token', hash: '#/signup'});
  b.pixel.load('px-1');
  b.settle();
  assert.equal(b.pixel.track('PageView', {}), 'held');
  assert.equal(b.tracks().length, 0);
});

test('the marketing routes are sent, including a path-style checkout return', () => {
  const b = boot();
  b.pixel.load('px-1');
  b.settle();
  for (const route of ['#/signup', '#/login', '#/home', '#/courses', '#/course/tarot-basics',
    '#/checkout/membership', '#/membership/tier-election', '#/create-profile', '#/welcome']) {
    b.go(route);
    assert.equal(b.pixel.track('PageView', {}), 'sent', route);
  }
  const ret = boot({pathname: '/checkout/return', search: '?session_id=cs_secret'});
  ret.pixel.load('px-1');
  ret.settle();
  assert.equal(ret.location.search, '', 'the session id is washed first');
  assert.equal(ret.pixel.track('Purchase', {}, 'order-7'), 'sent');
  ret.go('#/home');
  assert.equal(ret.pixel.track('PageView', {}), 'sent');
});

for (const location of [
  {pathname: '/offers/offer-1'},
  {hash: '#/offers/offer-1'},
]) {
  test(`public offer PageView requires consent: ${JSON.stringify(location)}`, () => {
    const b = boot(location);
    assert.equal(b.pixel.track('PageView', {}), 'dropped');
    assert.equal(b.scripts().length, 0);
    b.pixel.load('px-1');
    b.pixel.track('PageView', {}); // Router reports the same arrival while loading.
    b.settle();
    b.pixel.flush();
    b.pixel.flush();
    assert.deepEqual(b.tracks(), [['track', 'PageView', {}]]);
    b.pixel.revoke();
    assert.equal(b.pixel.track('PageView', {}), 'dropped');
    assert.equal(b.tracks().length, 1);
  });
}

for (const query of ['offer_link=secret', 'redirect=%2Finvite%2Fsecret', 'email=private', 'unknown=secret']) {
  for (const location of [
    {pathname: '/offers/offer-1', search: `?${query}&fbclid=TESTCLICK`},
    {hash: `#/offers/offer-1?${query}&utm_source=meta`},
  ]) {
    test(`public offer keeps sensitive query blocked: ${JSON.stringify(location)}`, () => {
      const b = boot(location);
      b.pixel.load('px-1');
      b.settle();
      assert.equal(b.pixel.track('PageView', {}), 'held');
      b.pixel.flush();
      assert.equal(b.tracks().length, 0);
      assert.ok((b.location.search + b.location.hash).includes(query));
    });
  }
}

test('public offer admits only tracking query and never a private document path', () => {
  const b = boot({pathname: '/offers/offer-1', search: '?fbclid=TESTCLICK&utm_source=meta'});
  b.pixel.load('px-1');
  b.settle();
  assert.equal(b.location.search, '');
  assert.deepEqual(b.tracks(), [['track', 'PageView', {}]]);

  const privatePath = boot({pathname: '/invite/secret', hash: '#/offers/offer-1'});
  privatePath.pixel.load('px-1');
  privatePath.settle();
  assert.equal(privatePath.pixel.track('PageView', {}), 'held');
  assert.equal(privatePath.tracks().length, 0);
});

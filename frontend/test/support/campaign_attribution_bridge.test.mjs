import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {webcrypto} from 'node:crypto';

const html = readFileSync(new URL('../../web/index.html', import.meta.url), 'utf8');
const source = html.match(/<script id="aveli-attribution">([\s\S]*?)<\/script>/)[1];
const query = '?utm_source=meta&utm_medium=paid_social&utm_campaign=100000000000000011&utm_term=100000000000000012&utm_content=100000000000000013';
function boot(search = query, {storage = new Map(), hash = '', brokenStorage = false, now = Date.now()} = {}) {
  let writes = 0, reads = 0, randomCalls = 0;
  const window = {
    location: {search, hash},
    crypto: {getRandomValues(a) { randomCalls++; return webcrypto.getRandomValues(a); }},
    sessionStorage: {
      getItem(k) {reads++; if (brokenStorage) throw Error(); return storage.get(k) ?? null;},
      setItem(k,v) {writes++; if (brokenStorage) throw Error(); storage.set(k,v);},
      removeItem(k) {writes++; if (brokenStorage) throw Error(); storage.delete(k);},
    },
  };
  vm.runInNewContext(source, {window, URLSearchParams, Date: {now: () => now}});
  return {bridge: window.__AVELI_ATTRIBUTION, storage, window,
    advance: ms => {now += ms;},
    counts: () => ({writes, reads, randomCalls}), grant: () => JSON.parse(window.__AVELI_ATTRIBUTION.grant())};
}
test('no storage, identity or requests before consent; survives URL cleanup', () => {
  const b = boot();
  assert.deepEqual(b.counts(), {writes:0, reads:0, randomCalls:0});
  b.window.location.search = '';
  const value = b.grant();
  assert.match(value.token, /^[0-9a-f]{64}$/);
  assert.equal(value.ad_id, '100000000000000013');
  assert.deepEqual(Object.keys(value).sort(), ['token','consent_version','campaign_id','adset_id','ad_id'].sort());
  assert.equal(value.consent_version, 4);
  assert.equal(JSON.parse(b.storage.get('aveli.campaign.v3')).consent_version, 4);
});
test('grant and reload reuse one consented flow', () => {
  const b = boot(), first = b.grant();
  assert.deepEqual(b.grant(), first);
  assert.deepEqual(boot('', {storage:b.storage}).grant(), first);
});
test('hash routing is supported', () => {
  assert.equal(boot('', {hash:'#/landing' + query}).grant().ad_id, '100000000000000013');
});
for (const suffix of ['&utm_campaign=999999', '&utm_content=someone%40example.com', '&utm_source=ig']) {
  test('duplicate or untrusted parameter rejected: ' + suffix.split('=')[0], () => {
    assert.equal(boot(query + suffix).grant(), null);
  });
}
test('incomplete or unresolved macro never becomes attribution', () => {
  assert.equal(boot('?utm_source=meta').grant(), null);
  assert.equal(boot(query.replace('100000000000000013', '{{ad.id}}')).grant(), null);
});
test('decline clears pending landing and saved flow; later grant cannot revive', () => {
  const b = boot();
  const token = b.grant().token;
  assert.equal(b.bridge.clear(), token);
  assert.equal(b.storage.size, 0);
  assert.equal(b.grant(), null);
  const pending = boot(); pending.bridge.clear();
  assert.equal(pending.grant(), null);
});
test('no expired flow restored', () => {
  const b = boot(); b.grant();
  assert.equal(boot('', {storage:b.storage, now:Date.now()+8*86400000}).grant(), null);
});
test('an open tab expires without reviving its original landing', () => {
  const b = boot(); b.grant();
  b.advance(8 * 86400000);
  assert.equal(b.grant(), null);
  assert.equal(b.storage.size, 0);
  assert.equal(b.counts().randomCalls, 1);
});
test('unavailable sessionStorage retains only this page in memory', () => {
  const b = boot(query, {brokenStorage:true});
  assert.equal(b.grant().token, b.grant().token);
});
test('new different campaign starts new flow, untagged reload does not', () => {
  const b = boot(); const token = b.grant().token;
  assert.notEqual(boot(query.replace('100000000000000013','100000000000000014'), {storage:b.storage}).grant().token, token);
});
test('a flow saved under consent version 3 is never restored', () => {
  const old = {campaign_id:'100000000000000011', adset_id:'100000000000000012', ad_id:'100000000000000013',
    token:'b'.repeat(64), consent_version:3, expires:Date.now() + 86400000};
  const storage = new Map([['aveli.campaign.v3', JSON.stringify(old)]]);
  const tagged = boot(query, {storage}).grant();
  assert.notEqual(tagged.token, old.token);
  assert.equal(tagged.consent_version, 4);
  assert.equal(JSON.parse(storage.get('aveli.campaign.v3')).consent_version, 4);
  const staleOnly = new Map([['aveli.campaign.v3', JSON.stringify(old)]]);
  assert.equal(boot('', {storage:staleOnly}).grant(), null);
  assert.equal(staleOnly.size, 0);
});
test('a flow saved under consent version 3 is still handed back for revocation', () => {
  const old = {campaign_id:'100000000000000011', adset_id:'100000000000000012', ad_id:'100000000000000013',
    token:'c'.repeat(64), consent_version:3, expires:Date.now() + 86400000};
  const storage = new Map([['aveli.campaign.v3', JSON.stringify(old)]]);
  const b = boot('', {storage});
  assert.equal(b.bridge.clear(), old.token);
  assert.equal(storage.size, 0);
  assert.equal(b.grant(), null);
  const taggedStorage = new Map([['aveli.campaign.v3', JSON.stringify(old)]]);
  const tagged = boot(query, {storage:taggedStorage});
  assert.equal(tagged.bridge.clear(), old.token);
  assert.equal(taggedStorage.size, 0);
  assert.equal(tagged.grant(), null);
  const granted = boot('', {storage:new Map([['aveli.campaign.v3', JSON.stringify(old)]])});
  assert.equal(granted.grant(), null);
  assert.equal(granted.bridge.clear(), null);
});

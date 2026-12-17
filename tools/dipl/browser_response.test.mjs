/** Real Chrome regression for the profile-response document lifecycle. */
import assert from 'node:assert/strict';
import http from 'node:http';
import test from 'node:test';
import { chromium } from '@playwright/test';
import { chromeOptions } from './browser_launch.mjs';
import { readJsonResponseForAction } from './browser_response.mjs';

test('profile action returns its real JSON before a later document reload', async () => {
  const profile = {
    badges_visible: false,
    badges: [{ label: 'Synthetic diploma, provversion 3', assessment_version: 3 }],
  };
  let profileReads = 0;
  const server = http.createServer((request, response) => {
    if (request.url === '/profiles/me') {
      profileReads += 1;
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify(profile));
      return;
    }
    response.setHeader('Content-Type', 'text/html');
    response.end(`<button id="profile">Se din profil</button><p id="badge"></p>
      <script>document.querySelector('#profile').onclick = async () => {
        const profile = await fetch('/profiles/me').then(response => response.json());
        history.pushState({}, '', '/profile');
        document.querySelector('#badge').textContent = profile.badges[0].label;
      };</script>`);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch(chromeOptions());
    const page = await browser.newPage();
    await page.route('**/*', route => new URL(route.request().url()).origin === origin
      ? route.continue() : route.abort('blockedbyclient'));
    await page.goto(origin);
    const { response, data } = await readJsonResponseForAction(
      page, reply => reply.url() === `${origin}/profiles/me`
        && reply.request().method() === 'GET',
      () => page.getByRole('button', { name: 'Se din profil', exact: true }).click(),
    );
    assert.equal(response.status(), 200);
    assert.deepEqual(data, profile);
    await page.waitForFunction(label => document.querySelector('#badge').textContent === label,
      data.badges[0].label);
    assert.equal(new URL(page.url()).pathname, '/profile');
    assert.equal(profileReads, 1);
    // Only navigate after the helper has returned the actual body. The test
    // does not require old CDP response handles to fail on any Chrome version.
    await page.reload({ waitUntil: 'load' });
    assert.deepEqual(data, profile);
    assert.equal(profileReads, 1);
  } finally {
    await browser?.close();
    await new Promise(resolve => server.close(resolve));
  }
});

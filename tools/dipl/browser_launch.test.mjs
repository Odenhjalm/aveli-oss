/** DIPL-B184-03-2026-10-04: Chrome and fixture admission contract. */
import assert from 'node:assert/strict';
import test from 'node:test';
import { chromeOptions, fixtureOwnerAllowed } from './browser_launch.mjs';

test('installed Chrome is selected portably without a platform-specific path', () => {
  const options = chromeOptions();
  assert.equal(options.channel, 'chrome');
  assert.equal(options.headless, true);
  assert.equal(options.executablePath, undefined);
});
test('an explicit absolute executable remains exact', () => {
  const options = chromeOptions({ executable: '/usr/bin/google-chrome', headed: true });
  assert.equal(options.executablePath, '/usr/bin/google-chrome');
  assert.equal(options.channel, undefined);
  assert.equal(options.headless, false);
});
test('relative executables cannot silently use PATH', () => {
  assert.throws(() => chromeOptions({ executable: 'chrome' }), /absolute_browser_executable/);
  assert.throws(() => chromeOptions({ executable: '' }), /absolute_browser_executable/);
});
test('fixture admission accepts only the two exact exercise owners', () => {
  assert.equal(fixtureOwnerAllowed('DIPL-SL21-2026-10-02'), true);
  assert.equal(fixtureOwnerAllowed('DIPL-B184-03-2026-10-04'), true);
  assert.equal(fixtureOwnerAllowed('DIPL-B184-IMPL-2026-10-04'), false);
  assert.equal(fixtureOwnerAllowed(undefined), false);
});

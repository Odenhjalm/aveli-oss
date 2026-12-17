/** DIPL-B184-03-2026-10-04: portable installed Chrome admission. */
import path from 'node:path';

export function chromeOptions({ executable, headed = false } = {}) {
  if (executable !== undefined && (typeof executable !== 'string'
      || !path.isAbsolute(executable) || executable.includes('\0'))) {
    throw new Error('absolute_browser_executable_required');
  }
  return {
    ...(executable === undefined ? { channel: 'chrome' } : { executablePath: executable }),
    headless: !headed,
    args: ['--disable-background-networking', '--disable-component-update', '--no-first-run'],
  };
}

export function fixtureOwnerAllowed(owner) {
  return ['DIPL-SL21-2026-10-02', 'DIPL-B184-03-2026-10-04'].includes(owner);
}

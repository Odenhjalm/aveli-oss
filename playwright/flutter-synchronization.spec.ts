import { expect, test } from '@playwright/test';
import fs from 'node:fs';
import {
  FlutterTextFieldInputError,
  fillFlutterTextField,
  synchronizeFlutterRoute,
  type FlutterSynchronizationPage
} from './support/flutterSynchronization';

test.describe('canonical Flutter synchronization layer', () => {
  for (const route of [
    {
      name: 'login',
      selectors: ['input[autocomplete="email"]']
    },
    {
      name: 'course_page',
      selectors: ['[data-testid="course-page"], [flt-semantics-identifier="course-page"]']
    },
    {
      name: 'teacher_classroom',
      selectors: [
        '[data-testid="teacher-live-join-readiness-action"]',
        '[flt-semantics-identifier="teacher-live-join-readiness-action"]'
      ]
    },
    {
      name: 'learner_classroom',
      selectors: [
        '[data-testid="classroom-live-join-readiness-action"]',
        '[flt-semantics-identifier="classroom-live-join-readiness-action"]'
      ]
    },
    {
      name: 'general_flutter_route',
      selectors: ['flt-semantics[role="button"]']
    }
  ]) {
    test(`waits deterministically for ${route.name}`, async () => {
      const page = new FakeFlutterPage();

      await synchronizeFlutterRoute(page, {
        routeName: route.name,
        interactiveSelectors: route.selectors,
        timeoutMs: 50
      });

      expect(page.events).toEqual([
        'waitForLoadState:domcontentloaded',
        `waitForFunction:flutter_bootstrap_complete:${route.name}`,
        `waitForFunction:flutter_semantics_or_placeholder:${route.name}`,
        `evaluate:flutter_semantics_enable:${route.name}`,
        `waitForFunction:flutter_semantics_available:${route.name}`,
        `waitForFunction:flutter_interactive_surface:${route.name}`
      ]);
      expect(page.interactiveSelectors).toEqual(route.selectors);
    });
  }

  test('fails closed when no route-specific interactive selector is provided', async () => {
    await expect(
      synchronizeFlutterRoute(new FakeFlutterPage(), {
        routeName: 'invalid_route',
        interactiveSelectors: [],
        timeoutMs: 50
      })
    ).rejects.toThrow(/no interactive readiness selector/);
  });

  test('acceptance harness does not use fixed sleep synchronization', () => {
    const harnessSources = [
      'playwright/support/flutterSynchronization.ts',
      'playwright/editor.spec.ts'
    ].map((sourcePath) => ({
      sourcePath,
      source: fs.readFileSync(sourcePath, 'utf8') as string
    }));

    for (const { sourcePath, source } of harnessSources) {
      expect(source, sourcePath).not.toContain('waitForTimeout');
      expect(source, sourcePath).not.toContain('setTimeout');
    }
  });

  test('browser predicates do not reference Node module helpers', async ({ page }) => {
    await page.setContent('<input autocomplete="email" aria-label="E-postadress" />');
    await page.evaluate(() => {
      (window as unknown as Record<string, { state: string }>).__AVELI_BOOT = {
        state: 'app_ready'
      };
    });
    await synchronizeFlutterRoute(page, {
      routeName: 'browser_serializable_login',
      interactiveSelectors: ['input[autocomplete="email"]'],
      timeoutMs: 10_000
    });
  });

  test('fills Flutter TextField through the browser keyboard bridge and verifies stable value', async ({ page }) => {
    await page.setContent('<input autocomplete="email" aria-label="E-postadress" />');

    const receipt = await fillFlutterTextField(page, {
      fieldName: 'login email field',
      selectors: ['input[autocomplete="email"]'],
      value: 'teacher@example.test',
      timeoutMs: 10_000
    });

    await expect(page.locator('input[autocomplete="email"]')).toHaveValue('teacher@example.test');
    expect(receipt).toMatchObject({
      fieldName: 'login email field',
      selector: 'input[autocomplete="email"]',
      expectedValueLength: 'teacher@example.test'.length,
      stableValueLength: 'teacher@example.test'.length
    });
  });

  test('retries when Flutter reconciliation resets a TextField value once', async ({ page }) => {
    await page.setContent(`
      <input autocomplete="email" aria-label="E-postadress" />
      <script>
        const input = document.querySelector('input[autocomplete="email"]');
        let resetsRemaining = 1;
        input.addEventListener('input', () => {
          if (resetsRemaining <= 0) return;
          resetsRemaining -= 1;
          requestAnimationFrame(() => {
            input.value = '';
          });
        });
      </script>
    `);

    const receipt = await fillFlutterTextField(page, {
      fieldName: 'login email field',
      selectors: ['input[autocomplete="email"]'],
      value: 'teacher@example.test',
      timeoutMs: 10_000,
      maxAttempts: 3
    });

    await expect(page.locator('input[autocomplete="email"]')).toHaveValue('teacher@example.test');
    expect(receipt.attempts).toBe(2);
  });

  test('fails closed when Flutter reconciliation keeps resetting a TextField value', async ({ page }) => {
    await page.setContent(`
      <input autocomplete="email" aria-label="E-postadress" />
      <script>
        const input = document.querySelector('input[autocomplete="email"]');
        input.addEventListener('input', () => {
          requestAnimationFrame(() => {
            input.value = '';
          });
        });
      </script>
    `);

    let failure: unknown;
    try {
      await fillFlutterTextField(page, {
        fieldName: 'login email field',
        selectors: ['input[autocomplete="email"]'],
        value: 'teacher@example.test',
        timeoutMs: 10_000,
        maxAttempts: 2
      });
    } catch (error) {
      failure = error;
    }

    expect(failure).toBeInstanceOf(FlutterTextFieldInputError);
    expect((failure as FlutterTextFieldInputError).code).toBe('input_reset_after_fill');
    expect((failure as FlutterTextFieldInputError).diagnostics).toMatchObject({
      attempts: 2,
      expectedValueLength: 'teacher@example.test'.length,
      stableValueLength: 0
    });
  });
});

class FakeFlutterPage implements FlutterSynchronizationPage {
  readonly events: string[] = [];
  interactiveSelectors: readonly string[] = [];

  async waitForLoadState(state?: string): Promise<void> {
    this.events.push(`waitForLoadState:${state ?? 'default'}`);
  }

  async waitForFunction<Arg>(
    _pageFunction: string | ((arg: Arg) => unknown),
    arg?: Arg
  ): Promise<void> {
    const payload = arg as { phase?: string; routeName?: string; selectors?: readonly string[] };
    this.events.push(`waitForFunction:${payload.phase}:${payload.routeName}`);
    if (payload.phase === 'flutter_interactive_surface') {
      this.interactiveSelectors = payload.selectors ?? [];
    }
  }

  async evaluate<Result, Arg>(
    _pageFunction: (arg: Arg) => Result | Promise<Result>,
    arg?: Arg
  ): Promise<Result> {
    const payload = arg as { phase?: string; routeName?: string };
    this.events.push(`evaluate:${payload.phase}:${payload.routeName}`);
    return true as Result;
  }
}

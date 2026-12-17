export type FlutterSynchronizationPage = {
  waitForLoadState?: (
    state?: string,
    options?: { timeout?: number }
  ) => Promise<unknown>;
  waitForFunction?: <Arg>(
    pageFunction: string | ((arg: Arg) => unknown),
    arg?: Arg,
    options?: { timeout?: number }
  ) => Promise<unknown>;
  evaluate?: <Result, Arg>(
    pageFunction: (arg: Arg) => Result | Promise<Result>,
    arg?: Arg
  ) => Promise<Result>;
};

export type FlutterTextFieldInputLocator = {
  first?: () => FlutterTextFieldInputLocator;
  nth?: (index: number) => FlutterTextFieldInputLocator;
  count?: () => Promise<number>;
  isVisible?: (options?: { timeout?: number }) => Promise<boolean>;
  isEnabled?: (options?: { timeout?: number }) => Promise<boolean>;
  waitFor?: (options?: { state?: 'attached' | 'detached' | 'visible' | 'hidden'; timeout?: number }) => Promise<unknown>;
  click?: (options?: { timeout?: number; force?: boolean }) => Promise<void>;
  fill?: (value: string, options?: { timeout?: number }) => Promise<void>;
  inputValue?: (options?: { timeout?: number }) => Promise<string>;
};

export type FlutterTextFieldKeyboard = {
  press: (key: string) => Promise<void>;
  insertText?: (text: string) => Promise<void>;
  type?: (text: string) => Promise<void>;
};

export type FlutterTextFieldInputPage = FlutterSynchronizationPage & {
  locator: (selector: string) => FlutterTextFieldInputLocator;
  keyboard?: FlutterTextFieldKeyboard;
};

export type FlutterSynchronizationOptions = {
  routeName: string;
  interactiveSelectors: readonly string[];
  timeoutMs: number;
};

export type FlutterApplicationReadinessOptions = {
  routeName: string;
  timeoutMs: number;
};

export type FlutterInteractiveSurfaceOptions = {
  routeName: string;
  interactiveSelectors: readonly string[];
  timeoutMs: number;
};

export type FlutterInteractiveSurfaceSnapshot = {
  state: 'ready' | 'not_rendered' | 'hidden' | 'disabled';
  selector?: string;
  elementCount: number;
  visibleCount: number;
  disabledCount: number;
};

export type FlutterTextFieldInputErrorCode =
  | 'input_not_found'
  | 'input_focus_failed'
  | 'input_value_unstable'
  | 'input_reset_after_fill';

export type FlutterTextFieldInputReceipt = {
  fieldName: string;
  selector: string;
  attempts: number;
  expectedValueLength: number;
  beforeValueLength: number;
  immediateValueLength: number;
  stableValueLength: number;
  focused: boolean | 'unknown';
  recentDomMutations: FlutterTextFieldMutationSummary[];
};

export type FlutterTextFieldInputOptions = {
  fieldName: string;
  selectors: readonly string[];
  value: string;
  timeoutMs: number;
  maxAttempts?: number;
  stableFrames?: number;
};

export type FlutterTextFieldMutationSummary = {
  type: string;
  attributeName?: string | null;
  targetTag?: string | null;
  targetAria?: string | null;
  added?: number;
  removed?: number;
};

export class FlutterTextFieldInputError extends Error {
  readonly code: FlutterTextFieldInputErrorCode;
  readonly diagnostics: FlutterTextFieldInputReceipt;

  constructor(
    code: FlutterTextFieldInputErrorCode,
    message: string,
    diagnostics: FlutterTextFieldInputReceipt
  ) {
    super(message);
    this.name = 'FlutterTextFieldInputError';
    this.code = code;
    this.diagnostics = diagnostics;
  }
}

const bootReadyState = 'app_ready';
const bootBridgeName = '__AVELI_BOOT';
const semanticsSelector =
  '[flt-semantics-identifier], flt-semantics[aria-label], flt-semantics[role], input[aria-label], textarea[aria-label]';
const semanticsPlaceholderSelector =
  'flt-semantics-placeholder[aria-label="Enable accessibility"]';

export async function synchronizeFlutterRoute(
  page: FlutterSynchronizationPage,
  options: FlutterSynchronizationOptions
): Promise<void> {
  if (options.interactiveSelectors.length === 0) {
    throw new Error(`Flutter route ${options.routeName} has no interactive readiness selector`);
  }

  await waitForFlutterApplicationReadiness(page, options);
  await waitForFlutterInteractiveSurface(page, options);
}

export async function waitForFlutterApplicationReadiness(
  page: FlutterSynchronizationPage,
  options: FlutterApplicationReadinessOptions
): Promise<void> {
  await page.waitForLoadState?.('domcontentloaded', { timeout: options.timeoutMs });
  await waitForFlutterBootstrapComplete(page, options);
  await ensureFlutterSemantics(page, options);
}

async function waitForFlutterBootstrapComplete(
  page: FlutterSynchronizationPage,
  options: FlutterApplicationReadinessOptions
): Promise<void> {
  await page.waitForFunction?.(
    ({ bootBridge, readyState }: { bootBridge: string; readyState: string }) => {
      const runtime = window as unknown as Record<string, { state?: string } | undefined>;
      return runtime[bootBridge]?.state === readyState;
    },
    {
      phase: 'flutter_bootstrap_complete',
      routeName: options.routeName,
      bootBridge: bootBridgeName,
      readyState: bootReadyState
    },
    { timeout: options.timeoutMs }
  );
}

async function ensureFlutterSemantics(
  page: FlutterSynchronizationPage,
  options: FlutterSynchronizationOptions
): Promise<void> {
  await page.waitForFunction?.(
    ({
      selector,
      placeholder
    }: {
      selector: string;
      placeholder: string;
    }) =>
      document.querySelectorAll(selector).length > 0 ||
      !!document.querySelector(placeholder),
    {
      phase: 'flutter_semantics_or_placeholder',
      routeName: options.routeName,
      selector: semanticsSelector,
      placeholder: semanticsPlaceholderSelector
    },
    { timeout: options.timeoutMs }
  );

  await page.evaluate?.(
    ({ placeholder }: { placeholder: string }) => {
      const toggle = document.querySelector(placeholder);
      if (!(toggle instanceof HTMLElement)) return false;
      toggle.focus();
      toggle.click();
      return true;
    },
    {
      phase: 'flutter_semantics_enable',
      routeName: options.routeName,
      placeholder: semanticsPlaceholderSelector
    }
  );

  await page.waitForFunction?.(
    ({ selector }: { selector: string }) =>
      document.querySelectorAll(selector).length > 0,
    {
      phase: 'flutter_semantics_available',
      routeName: options.routeName,
      selector: semanticsSelector
    },
    { timeout: options.timeoutMs }
  );
}

export async function waitForFlutterInteractiveSurface(
  page: FlutterSynchronizationPage,
  options: FlutterInteractiveSurfaceOptions
): Promise<void> {
  if (options.interactiveSelectors.length === 0) {
    throw new Error(`Flutter route ${options.routeName} has no interactive readiness selector`);
  }

  await page.waitForFunction?.(
    ({ selectors }: { selectors: readonly string[] }) =>
      selectors.some((selector) =>
        Array.from(document.querySelectorAll(selector)).some((element) => {
          const style = window.getComputedStyle(element);
          if (style.display === 'none' || style.visibility === 'hidden') return false;
          const rect = element.getBoundingClientRect();
          if (rect.width <= 0 || rect.height <= 0) return false;
          if (element.hasAttribute('disabled')) return false;
          if (element.getAttribute('aria-disabled') === 'true') return false;
          return true;
        })
      ),
    {
      phase: 'flutter_interactive_surface',
      routeName: options.routeName,
      selectors: options.interactiveSelectors
    },
    { timeout: options.timeoutMs }
  );
}

export async function inspectFlutterInteractiveSurface(
  page: FlutterSynchronizationPage,
  selectors: readonly string[]
): Promise<FlutterInteractiveSurfaceSnapshot> {
  const fallback: FlutterInteractiveSurfaceSnapshot = {
    state: 'not_rendered',
    elementCount: 0,
    visibleCount: 0,
    disabledCount: 0
  };
  if (!page.evaluate) return fallback;

  return page.evaluate<FlutterInteractiveSurfaceSnapshot, { selectors: readonly string[] }>(
    ({ selectors: inspectedSelectors }) => {
      let elementCount = 0;
      let visibleCount = 0;
      let disabledCount = 0;
      let firstMatchedSelector: string | undefined;

      for (const selector of inspectedSelectors) {
        const elements = Array.from(document.querySelectorAll(selector));
        if (elements.length > 0 && firstMatchedSelector === undefined) {
          firstMatchedSelector = selector;
        }
        elementCount += elements.length;
        for (const element of elements) {
          const style = window.getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          const visible =
            style.display !== 'none' &&
            style.visibility !== 'hidden' &&
            rect.width > 0 &&
            rect.height > 0;
          const disabled =
            element.hasAttribute('disabled') ||
            element.getAttribute('aria-disabled') === 'true';
          if (visible) visibleCount += 1;
          if (disabled) disabledCount += 1;
          if (visible && !disabled) {
            return {
              state: 'ready',
              selector,
              elementCount,
              visibleCount,
              disabledCount
            };
          }
        }
      }

      if (elementCount === 0) {
        return {
          state: 'not_rendered',
          elementCount,
          visibleCount,
          disabledCount
        };
      }
      return {
        state: visibleCount === 0 ? 'hidden' : 'disabled',
        selector: firstMatchedSelector,
        elementCount,
        visibleCount,
        disabledCount
      };
    },
    { selectors }
  );
}

export async function fillFlutterTextField(
  page: FlutterTextFieldInputPage,
  options: FlutterTextFieldInputOptions
): Promise<FlutterTextFieldInputReceipt> {
  if (options.selectors.length === 0) {
    throw new Error(`Flutter TextField ${options.fieldName} has no input selectors`);
  }

  const maxAttempts = Math.max(1, options.maxAttempts ?? 3);
  const stableFrames = Math.max(1, options.stableFrames ?? 3);
  let lastReceipt = emptyTextFieldReceipt(options, 'unknown', 0);
  let lastCode: FlutterTextFieldInputErrorCode = 'input_value_unstable';

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const selected = await findFlutterTextFieldInput(page, options);
    if (!selected) {
      lastReceipt = emptyTextFieldReceipt(options, 'unknown', attempt);
      lastCode = 'input_not_found';
      break;
    }

    const beforeValue = await readLocatorInputValue(selected.locator, options.timeoutMs);
    await selected.locator.click?.({ timeout: options.timeoutMs });
    const focused = await inspectFlutterTextFieldFocus(page, options.selectors);
    if (focused.focused === false) {
      lastReceipt = {
        ...emptyTextFieldReceipt(options, selected.selector, attempt),
        beforeValueLength: beforeValue.length,
        focused: false,
        recentDomMutations: focused.recentDomMutations
      };
      lastCode = 'input_focus_failed';
      continue;
    }

    await clearAndEnterFlutterText(page, selected.locator, options.value, options.timeoutMs);
    const immediateValue = await readLocatorInputValue(selected.locator, options.timeoutMs);
    const stability = await inspectFlutterTextFieldStability(page, {
      selectors: options.selectors,
      expectedValue: options.value,
      stableFrames
    });
    const stableValueLength = stability.valueLength;
    lastReceipt = {
      fieldName: options.fieldName,
      selector: selected.selector,
      attempts: attempt,
      expectedValueLength: options.value.length,
      beforeValueLength: beforeValue.length,
      immediateValueLength: immediateValue.length,
      stableValueLength,
      focused: stability.focused,
      recentDomMutations: stability.recentDomMutations
    };

    if (stability.stable && stableValueLength === options.value.length) {
      return lastReceipt;
    }

    lastCode =
      immediateValue.length > 0 && stableValueLength === 0
        ? 'input_reset_after_fill'
        : 'input_value_unstable';
  }

  throw new FlutterTextFieldInputError(
    lastCode,
    `Flutter TextField ${options.fieldName} did not retain the expected value`,
    lastReceipt
  );
}

async function findFlutterTextFieldInput(
  page: FlutterTextFieldInputPage,
  options: FlutterTextFieldInputOptions
): Promise<{ selector: string; locator: FlutterTextFieldInputLocator } | undefined> {
  try {
    await page.waitForFunction?.(
      ({ selectors }: { selectors: readonly string[] }) =>
        selectors.some((selector) =>
          Array.from(document.querySelectorAll(selector)).some((element) => {
            if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement)) {
              return false;
            }
            const style = window.getComputedStyle(element);
            const rect = element.getBoundingClientRect();
            return (
              style.display !== 'none' &&
              style.visibility !== 'hidden' &&
              rect.width > 0 &&
              rect.height > 0 &&
              !element.disabled &&
              element.getAttribute('aria-disabled') !== 'true'
            );
          })
        ),
      {
        phase: 'flutter_text_field_input_available',
        routeName: options.fieldName,
        selectors: options.selectors
      },
      { timeout: options.timeoutMs }
    );
  } catch {
    return undefined;
  }

  for (const selector of options.selectors) {
    const locator = page.locator(selector).first?.() ?? page.locator(selector);
    const count = await locator.count?.();
    if (count === 0) continue;
    const visible = await locator.isVisible?.({ timeout: options.timeoutMs });
    const enabled = await locator.isEnabled?.({ timeout: options.timeoutMs });
    if (visible === false || enabled === false) continue;
    return { selector, locator };
  }
  return undefined;
}

async function clearAndEnterFlutterText(
  page: FlutterTextFieldInputPage,
  locator: FlutterTextFieldInputLocator,
  value: string,
  timeoutMs: number
): Promise<void> {
  if (page.keyboard) {
    await page.keyboard.press('ControlOrMeta+A');
    await page.keyboard.press('Backspace');
    if (page.keyboard.insertText) {
      await page.keyboard.insertText(value);
      return;
    }
    if (page.keyboard.type) {
      await page.keyboard.type(value);
      return;
    }
  }
  await locator.fill?.('', { timeout: timeoutMs });
  await locator.fill?.(value, { timeout: timeoutMs });
}

async function readLocatorInputValue(
  locator: FlutterTextFieldInputLocator,
  timeoutMs: number
): Promise<string> {
  return await locator.inputValue?.({ timeout: timeoutMs }) ?? '';
}

async function inspectFlutterTextFieldFocus(
  page: FlutterTextFieldInputPage,
  selectors: readonly string[]
): Promise<{ focused: boolean | 'unknown'; recentDomMutations: FlutterTextFieldMutationSummary[] }> {
  if (!page.evaluate) {
    return { focused: 'unknown', recentDomMutations: [] };
  }
  try {
    return await page.evaluate<
      { focused: boolean | 'unknown'; recentDomMutations: FlutterTextFieldMutationSummary[] },
      { phase: string; selectors: readonly string[] }
    >(
      ({ selectors: inspectedSelectors }) => {
        function findVisibleTextInput(selectors: readonly string[]): HTMLInputElement | HTMLTextAreaElement | undefined {
          for (const selector of selectors) {
            const elements = Array.from(document.querySelectorAll(selector));
            for (const element of elements) {
              if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement)) {
                continue;
              }
              const style = window.getComputedStyle(element);
              const rect = element.getBoundingClientRect();
              const visible =
                style.display !== 'none' &&
                style.visibility !== 'hidden' &&
                rect.width > 0 &&
                rect.height > 0 &&
                !element.disabled &&
                element.getAttribute('aria-disabled') !== 'true';
              if (visible) return element;
            }
          }
          return undefined;
        }

        const input = findVisibleTextInput(inspectedSelectors);
        return {
          focused: input ? document.activeElement === input : false,
          recentDomMutations: []
        };
      },
      { phase: 'flutter_text_field_focus_state', selectors }
    );
  } catch {
    return { focused: 'unknown', recentDomMutations: [] };
  }
}

async function inspectFlutterTextFieldStability(
  page: FlutterTextFieldInputPage,
  options: {
    selectors: readonly string[];
    expectedValue: string;
    stableFrames: number;
  }
): Promise<{
  stable: boolean;
  valueLength: number;
  focused: boolean | 'unknown';
  recentDomMutations: FlutterTextFieldMutationSummary[];
}> {
  if (!page.evaluate) {
    return { stable: true, valueLength: options.expectedValue.length, focused: 'unknown', recentDomMutations: [] };
  }
  return await page.evaluate<
    {
      stable: boolean;
      valueLength: number;
      focused: boolean | 'unknown';
      recentDomMutations: FlutterTextFieldMutationSummary[];
    },
    { phase: string; selectors: readonly string[]; expectedValue: string; stableFrames: number }
  >(
    ({ selectors, expectedValue, stableFrames }) =>
      new Promise((resolve) => {
        function findVisibleTextInput(selectors: readonly string[]): HTMLInputElement | HTMLTextAreaElement | undefined {
          for (const selector of selectors) {
            const elements = Array.from(document.querySelectorAll(selector));
            for (const element of elements) {
              if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement)) {
                continue;
              }
              const style = window.getComputedStyle(element);
              const rect = element.getBoundingClientRect();
              const visible =
                style.display !== 'none' &&
                style.visibility !== 'hidden' &&
                rect.width > 0 &&
                rect.height > 0 &&
                !element.disabled &&
                element.getAttribute('aria-disabled') !== 'true';
              if (visible) return element;
            }
          }
          return undefined;
        }

        const mutations: FlutterTextFieldMutationSummary[] = [];
        const observer = new MutationObserver((records) => {
          for (const record of records.slice(0, 10)) {
            mutations.push({
              type: record.type,
              attributeName: record.attributeName,
              targetTag: (record.target as Element | null)?.tagName?.toLowerCase?.() ?? null,
              targetAria: (record.target as Element | null)?.getAttribute?.('aria-label') ?? null,
              added: record.addedNodes.length,
              removed: record.removedNodes.length
            });
          }
          while (mutations.length > 20) mutations.shift();
        });
        observer.observe(document.body, {
          subtree: true,
          childList: true,
          attributes: true,
          attributeFilter: ['aria-label', 'value']
        });

        let remainingFrames = stableFrames;
        let stable = true;
        let valueLength = 0;
        let focused: boolean | 'unknown' = 'unknown';

        function finish(): void {
          observer.disconnect();
          resolve({
            stable,
            valueLength,
            focused,
            recentDomMutations: mutations
          });
        }

        function tick(): void {
          const input = findVisibleTextInput(selectors);
          if (!input) {
            stable = false;
            valueLength = 0;
            focused = false;
            finish();
            return;
          }
          valueLength = input.value.length;
          focused = document.activeElement === input;
          if (input.value !== expectedValue) {
            stable = false;
          }
          remainingFrames -= 1;
          if (remainingFrames <= 0) {
            finish();
            return;
          }
          requestAnimationFrame(tick);
        }

        requestAnimationFrame(tick);
      }),
    { phase: 'flutter_text_field_stability', ...options }
  );
}

function emptyTextFieldReceipt(
  options: FlutterTextFieldInputOptions,
  selector: string,
  attempts: number
): FlutterTextFieldInputReceipt {
  return {
    fieldName: options.fieldName,
    selector,
    attempts,
    expectedValueLength: options.value.length,
    beforeValueLength: 0,
    immediateValueLength: 0,
    stableValueLength: 0,
    focused: 'unknown',
    recentDomMutations: []
  };
}

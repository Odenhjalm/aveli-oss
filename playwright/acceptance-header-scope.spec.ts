import { expect, test } from '@playwright/test';
import type { E2ERuntimeConfig } from './support/e2eRuntimeConfig';
import {
  ACCEPTANCE_PARTY_HEADER,
  ACCEPTANCE_RUNNER_HEADER,
  acceptanceFirstPartyOrigins,
  installOriginScopedAcceptanceHeaders,
  isAcceptanceFirstPartyUrl,
  type OriginScopedAcceptanceHeaderContext,
  type OriginScopedAcceptanceHeaderRequest,
  type OriginScopedAcceptanceHeaderRoute
} from './support/acceptanceHeaderScope';
const FIXTURE_RUNNER_ID = 'local-two-party-fixture';

test.describe('origin-scoped acceptance headers', () => {
  test('classifies configured local sandbox origins as first-party', () => {
    const origins = acceptanceFirstPartyOrigins(localSandboxConfig());

    expect(Array.from(origins).sort()).toEqual([
      'http://127.0.0.1:3000',
      'http://127.0.0.1:8080',
      'http://api.aveli.local:8080',
      'http://app.aveli.local:3000',
      'http://localhost:3000',
      'http://localhost:8080'
    ]);
    expect(isAcceptanceFirstPartyUrl('http://127.0.0.1:3000/main.dart.js', origins)).toBe(true);
    expect(isAcceptanceFirstPartyUrl('http://127.0.0.1:8080/readyz', origins)).toBe(true);
    expect(isAcceptanceFirstPartyUrl('http://api.aveli.local:8080/readyz', origins)).toBe(true);
    expect(isAcceptanceFirstPartyUrl('http://app.aveli.local:3000/', origins)).toBe(true);
  });

  test('keeps acceptance headers off third-party Flutter engine and font origins', async () => {
    const context = new FakeHeaderContext();

    await installOriginScopedAcceptanceHeaders({
      context,
      config: localSandboxConfig(),
      party: 'teacher',
      runnerId: FIXTURE_RUNNER_ID
    });

    const firstParty = await context.continuedHeadersFor('http://127.0.0.1:3000/main.dart.js');
    expect(firstParty).toMatchObject({
      [ACCEPTANCE_RUNNER_HEADER]: FIXTURE_RUNNER_ID,
      [ACCEPTANCE_PARTY_HEADER]: 'teacher'
    });

    const api = await context.continuedHeadersFor('http://127.0.0.1:8080/admin/ops/local-sandbox/e2e-traces');
    expect(api).toMatchObject({
      [ACCEPTANCE_RUNNER_HEADER]: FIXTURE_RUNNER_ID,
      [ACCEPTANCE_PARTY_HEADER]: 'teacher'
    });

    for (const thirdPartyUrl of [
      'https://www.gstatic.com/flutter-canvaskit/chromium/canvaskit.js',
      'https://fonts.gstatic.com/s/roboto/v32/KFOmCnqEu92Fr1Me4GZLCzYlKw.woff2',
      'https://storage.googleapis.com/canvaskit-assets/canvaskit.wasm',
      'https://cdn.jsdelivr.net/npm/example/index.js',
      'https://esm.sh/example',
      'https://unpkg.com/example/index.js'
    ]) {
      const thirdParty = await context.continuedHeadersFor(thirdPartyUrl);
      expect(thirdParty, thirdPartyUrl).not.toHaveProperty(ACCEPTANCE_RUNNER_HEADER);
      expect(thirdParty, thirdPartyUrl).not.toHaveProperty(ACCEPTANCE_PARTY_HEADER);
    }
  });

  test('scopes staging headers only to configured staging origins', () => {
    const origins = acceptanceFirstPartyOrigins(stagingConfig());

    expect(isAcceptanceFirstPartyUrl('https://api.staging.aveli.example/readyz', origins)).toBe(true);
    expect(isAcceptanceFirstPartyUrl('https://app.staging.aveli.example/', origins)).toBe(true);
    expect(isAcceptanceFirstPartyUrl('https://www.gstatic.com/flutter-canvaskit/canvaskit.js', origins)).toBe(false);
    expect(isAcceptanceFirstPartyUrl('http://127.0.0.1:8080/readyz', origins)).toBe(false);
  });
});

class FakeHeaderContext implements OriginScopedAcceptanceHeaderContext {
  private handler?: (
    route: OriginScopedAcceptanceHeaderRoute,
    request: OriginScopedAcceptanceHeaderRequest
  ) => Promise<unknown> | unknown;

  async route(
    _url: string,
    handler: (
      route: OriginScopedAcceptanceHeaderRoute,
      request: OriginScopedAcceptanceHeaderRequest
    ) => Promise<unknown> | unknown
  ): Promise<void> {
    this.handler = handler;
  }

  async continuedHeadersFor(url: string): Promise<Record<string, string>> {
    if (!this.handler) throw new Error('route handler was not installed');
    const route = new FakeHeaderRoute();
    await this.handler(route, new FakeHeaderRequest(url));
    return route.headers ?? {};
  }
}

class FakeHeaderRoute implements OriginScopedAcceptanceHeaderRoute {
  headers?: Record<string, string>;

  async continue(options?: { headers?: Record<string, string> }): Promise<void> {
    this.headers = options?.headers ?? {};
  }
}

class FakeHeaderRequest implements OriginScopedAcceptanceHeaderRequest {
  constructor(private readonly requestUrl: string) {}

  url(): string {
    return this.requestUrl;
  }

  headers(): Record<string, string> {
    return { accept: '*/*' };
  }
}

function localSandboxConfig(): E2ERuntimeConfig {
  return baseConfig({
    targetEnv: 'local_sandbox',
    traceEnvironment: 'local',
    apiBaseUrl: 'http://127.0.0.1:8080',
    frontendBaseUrl: 'http://127.0.0.1:3000'
  });
}

function stagingConfig(): E2ERuntimeConfig {
  return baseConfig({
    targetEnv: 'staging',
    traceEnvironment: 'staging',
    apiBaseUrl: 'https://api.staging.aveli.example',
    frontendBaseUrl: 'https://app.staging.aveli.example'
  });
}

function baseConfig(options: {
  targetEnv: E2ERuntimeConfig['targetEnv'];
  traceEnvironment: E2ERuntimeConfig['traceEnvironment'];
  apiBaseUrl: string;
  frontendBaseUrl: string;
}): E2ERuntimeConfig {
  return {
    ...options,
    identityResolution: {
      kind: 'synthetic_trace_owned',
      environmentClass: options.targetEnv as Exclude<E2ERuntimeConfig['targetEnv'], 'production'>,
      setupBoundary: options.traceEnvironment === 'local'
        ? 'local_sandbox_trace_setup'
        : 'staging_trace_setup',
      traceOwnedIdentitiesRequired: true,
      cleanupRequired: true
    },
    credentials: {},
    sources: {
      envFilePath: '/tmp/e2e.env',
      targetEnv: 'option',
      credentials: {}
    },
    diagnostics: {
      targetEnv: options.targetEnv,
      traceEnvironment: options.traceEnvironment,
      envFile: 'e2e.env',
      apiBaseUrl: options.apiBaseUrl,
      frontendBaseUrl: options.frontendBaseUrl,
      identityResolution: {
        kind: 'synthetic_trace_owned',
        environmentClass: options.targetEnv as Exclude<E2ERuntimeConfig['targetEnv'], 'production'>,
        setupBoundary: options.traceEnvironment === 'local'
          ? 'local_sandbox_trace_setup'
          : 'staging_trace_setup',
        traceOwnedIdentitiesRequired: true,
        cleanupRequired: true
      },
      credentialKeys: {},
      credentials: { syntheticTraceOwned: true },
      legacyCredentialKeysRejected: [],
      forbiddenCredentialKeysRejected: [],
      sandboxAccountsCreatedByTrace: true
    }
  };
}

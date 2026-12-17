import type { E2ERuntimeConfig } from './e2eRuntimeConfig';

export const ACCEPTANCE_RUNNER_HEADER = 'x-aveli-acceptance-runner';
export const ACCEPTANCE_PARTY_HEADER = 'x-aveli-acceptance-party';

export type AcceptanceHeaderParty = 'teacher' | 'learner';

export type OriginScopedAcceptanceHeaderContext = {
  route: (
    url: string,
    handler: (
      route: OriginScopedAcceptanceHeaderRoute,
      request: OriginScopedAcceptanceHeaderRequest
    ) => Promise<unknown> | unknown
  ) => Promise<unknown>;
};

export type OriginScopedAcceptanceHeaderRoute = {
  continue: (options?: { headers?: Record<string, string> }) => Promise<unknown> | unknown;
};

export type OriginScopedAcceptanceHeaderRequest = {
  url: () => string;
  headers: () => Record<string, string>;
};

export async function installOriginScopedAcceptanceHeaders(options: {
  context: OriginScopedAcceptanceHeaderContext;
  config: E2ERuntimeConfig;
  party: AcceptanceHeaderParty;
  runnerId: string;
}): Promise<void> {
  const firstPartyOrigins = acceptanceFirstPartyOrigins(options.config);
  const acceptanceHeaders = acceptanceHeadersForParty(options.runnerId, options.party);

  await options.context.route('**/*', async (route, request) => {
    if (!isAcceptanceFirstPartyUrl(request.url(), firstPartyOrigins)) {
      await route.continue();
      return;
    }

    await route.continue({
      headers: {
        ...request.headers(),
        ...acceptanceHeaders
      }
    });
  });
}

export function acceptanceHeadersForParty(
  runnerId: string,
  party: AcceptanceHeaderParty
): Record<string, string> {
  return {
    [ACCEPTANCE_RUNNER_HEADER]: runnerId,
    [ACCEPTANCE_PARTY_HEADER]: party
  };
}

export function acceptanceFirstPartyOrigins(config: E2ERuntimeConfig): ReadonlySet<string> {
  const origins = new Set<string>([
    originOf(config.apiBaseUrl),
    originOf(config.frontendBaseUrl)
  ]);

  if (config.targetEnv === 'local_sandbox' || config.targetEnv === 'sandbox') {
    addLocalAliasOrigins(origins, config.apiBaseUrl, [
      '127.0.0.1',
      'localhost',
      'api.aveli.local'
    ]);
    addLocalAliasOrigins(origins, config.frontendBaseUrl, [
      '127.0.0.1',
      'localhost',
      'app.aveli.local'
    ]);
  }

  return origins;
}

export function isAcceptanceFirstPartyUrl(
  requestUrl: string,
  firstPartyOrigins: ReadonlySet<string>
): boolean {
  try {
    return firstPartyOrigins.has(new URL(requestUrl).origin);
  } catch {
    return false;
  }
}

function addLocalAliasOrigins(
  origins: Set<string>,
  baseUrl: string,
  hostnames: readonly string[]
): void {
  const base = new URL(baseUrl);
  for (const hostname of hostnames) {
    const url = new URL(base.toString());
    url.hostname = hostname;
    origins.add(url.origin);
  }
}

function originOf(rawUrl: string): string {
  return new URL(rawUrl).origin;
}

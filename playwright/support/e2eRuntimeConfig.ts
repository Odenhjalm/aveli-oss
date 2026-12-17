import { lookup } from 'node:dns/promises';
import fs from 'node:fs';
import path from 'node:path';
import { parse as parseDotenv } from 'dotenv';

export const E2E_TARGET_ENVIRONMENTS = [
  'local_sandbox',
  'sandbox',
  'staging',
  'ephemeral_acceptance',
  'browser_validation',
  'performance_acceptance',
  'production'
] as const;

export type E2ETargetEnvironment = (typeof E2E_TARGET_ENVIRONMENTS)[number];
export type E2ETraceEnvironment = 'local' | 'staging' | 'production';

export const NON_PRODUCTION_E2E_TARGET_ENVIRONMENTS = [
  'local_sandbox',
  'sandbox',
  'staging',
  'ephemeral_acceptance',
  'browser_validation',
  'performance_acceptance'
] as const;

export const PRODUCTION_E2E_CREDENTIAL_KEYS = [
  'E2E_TEACHER_LOGIN',
  'E2E_TEACHER_PASSWORD',
  'E2E_LEARNER_LOGIN',
  'E2E_LEARNER_PASSWORD'
] as const;

export const FORBIDDEN_NON_PRODUCTION_E2E_CREDENTIAL_KEYS = [
  'E2E_ADMIN_LOGIN',
  'E2E_ADMIN_PASSWORD',
  'E2E_TEACHER_LOGIN',
  'E2E_TEACHER_PASSWORD',
  'E2E_LEARNER_LOGIN',
  'E2E_LEARNER_PASSWORD'
] as const;

export const LEGACY_E2E_CREDENTIAL_KEYS = [
  'E2E_EMAIL',
  'E2E_PASSWORD'
] as const;

const URL_KEYS = ['API_BASE_URL', 'FRONTEND_BASE_URL', 'FRONTEND_URL'] as const;
const LOCAL_SANDBOX_CANONICAL_HOSTS = ['api.aveli.local', 'app.aveli.local'] as const;
const LOCAL_SANDBOX_LOOPBACK_API_BASE_URL = 'http://127.0.0.1:8080';
const LOCAL_SANDBOX_LOOPBACK_FRONTEND_BASE_URL = 'http://127.0.0.1:3000';
const PROCESS_ENV_CONTROL_KEYS = [
  'AVELI_E2E_TARGET_ENV',
  'AVELI_E2E_ENV_FILE',
  'AVELI_E2E_CREDENTIAL_FALLBACK',
  'E2E_CREDENTIAL_FALLBACK'
] as const;

type EnvMap = Record<string, string | undefined>;
type CanonicalLocalHostAvailability = (
  hostname: string
) => boolean | Promise<boolean>;

type CredentialSource = 'env-file' | 'process-env';
type TargetSource = 'option' | 'process-env';

export type E2ECredentialPair = {
  login: string;
  password: string;
};

export type E2EIdentityResolution =
  | {
      kind: 'synthetic_trace_owned';
      environmentClass: Exclude<E2ETargetEnvironment, 'production'>;
      setupBoundary: 'local_sandbox_trace_setup' | 'staging_trace_setup';
      traceOwnedIdentitiesRequired: true;
      cleanupRequired: true;
    }
  | {
      kind: 'canonical_production_e2e';
      environmentClass: 'production';
      setupBoundary: 'production_e2e_identity';
      traceOwnedIdentitiesRequired: false;
      cleanupRequired: false;
    };

export type E2ERuntimeCredentials = {
  production?: {
    teacher: E2ECredentialPair;
    learner: E2ECredentialPair;
  };
};

export type E2ERuntimeConfig = {
  targetEnv: E2ETargetEnvironment;
  traceEnvironment: E2ETraceEnvironment;
  apiBaseUrl: string;
  frontendBaseUrl: string;
  identityResolution: E2EIdentityResolution;
  credentials: E2ERuntimeCredentials;
  sources: {
    envFilePath: string;
    targetEnv: TargetSource;
    credentials: Record<string, CredentialSource>;
  };
  diagnostics: E2ERuntimeDiagnostics;
};

export type E2ERuntimeDiagnostics = {
  targetEnv: E2ETargetEnvironment;
  traceEnvironment: E2ETraceEnvironment;
  envFile: string;
  apiBaseUrl: string;
  frontendBaseUrl: string;
  identityResolution: E2EIdentityResolution;
  credentialKeys: Record<string, {
    present: boolean;
    source: CredentialSource;
  }>;
  credentials: {
    production?: {
      teacher: { login: string; password: string };
      learner: { login: string; password: string };
    };
    syntheticTraceOwned?: true;
  };
  legacyCredentialKeysRejected: readonly string[];
  forbiddenCredentialKeysRejected: readonly string[];
  sandboxAccountsCreatedByTrace: true;
};

export type LoadE2ERuntimeConfigOptions = {
  repoRoot?: string;
  envFilePath?: string;
  targetEnv?: string;
  processEnv?: EnvMap;
  canonicalLocalHostAvailable?: CanonicalLocalHostAvailability;
};

export class E2EConfigError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = 'E2EConfigError';
    this.code = code;
    this.details = details;
  }
}

export async function loadE2ERuntimeConfig(
  options: LoadE2ERuntimeConfigOptions = {}
): Promise<E2ERuntimeConfig> {
  const repoRoot = path.resolve(options.repoRoot ?? process.cwd());
  const processEnv = options.processEnv ?? process.env;
  const targetEnvRaw = options.targetEnv ?? processEnv.AVELI_E2E_TARGET_ENV;
  const targetEnv = normalizeTargetEnvironment(targetEnvRaw);
  const targetSource: TargetSource = options.targetEnv ? 'option' : 'process-env';
  const envFilePath = resolveEnvFilePath({
    repoRoot,
    targetEnv,
    explicitPath: options.envFilePath ?? processEnv.AVELI_E2E_ENV_FILE
  });
  const fileEnv = readEnvFile(envFilePath);
  const runtimeEnv = mergeRuntimeEnv(fileEnv, processEnv);

  rejectLegacyCredentials(fileEnv, processEnv);
  rejectLegacyFallbackRequests(runtimeEnv);
  if (isProductionTarget(targetEnv)) {
    rejectProductionAdminCredentials(fileEnv, processEnv);
  } else {
    rejectForbiddenNonProductionCredentials(fileEnv, processEnv);
  }

  const missing = [
    'API_BASE_URL'
  ].filter((key) => !nonEmpty(runtimeEnv[key]));
  if (isProductionTarget(targetEnv)) {
    missing.push(
      ...PRODUCTION_E2E_CREDENTIAL_KEYS.filter((key) => !nonEmpty(runtimeEnv[key]))
    );
  }
  if (!nonEmpty(runtimeEnv.FRONTEND_BASE_URL) && !nonEmpty(runtimeEnv.FRONTEND_URL)) {
    missing.push('FRONTEND_BASE_URL or FRONTEND_URL');
  }
  if (missing.length > 0) {
    throw new E2EConfigError(
      'missing_e2e_config_keys',
      `Missing required E2E runtime config keys: ${missing.join(', ')}`,
      { missing }
    );
  }

  const requestedApiBaseUrl = normalizeUrl(runtimeEnv.API_BASE_URL, 'API_BASE_URL');
  const requestedFrontendBaseUrl = normalizeUrl(
    runtimeEnv.FRONTEND_BASE_URL || runtimeEnv.FRONTEND_URL,
    'FRONTEND_BASE_URL'
  );
  const { apiBaseUrl, frontendBaseUrl } = await resolveRuntimeUrls({
    targetEnv,
    apiBaseUrl: requestedApiBaseUrl,
    frontendBaseUrl: requestedFrontendBaseUrl,
    processEnv,
    canonicalLocalHostAvailable: options.canonicalLocalHostAvailable ?? defaultCanonicalLocalHostAvailable
  });
  validateTargetUrlAlignment(targetEnv, apiBaseUrl, frontendBaseUrl);
  const traceEnvironment = traceEnvironmentForTarget(targetEnv);
  const identityResolution = identityResolutionForTarget(targetEnv);

  const credentialSources = credentialSourceMap(fileEnv, processEnv);
  const credentials: E2ERuntimeCredentials = isProductionTarget(targetEnv)
    ? {
        production: {
          teacher: {
            login: requiredValue(runtimeEnv.E2E_TEACHER_LOGIN, 'E2E_TEACHER_LOGIN'),
            password: requiredValue(
              runtimeEnv.E2E_TEACHER_PASSWORD,
              'E2E_TEACHER_PASSWORD'
            )
          },
          learner: {
            login: requiredValue(runtimeEnv.E2E_LEARNER_LOGIN, 'E2E_LEARNER_LOGIN'),
            password: requiredValue(
              runtimeEnv.E2E_LEARNER_PASSWORD,
              'E2E_LEARNER_PASSWORD'
            )
          }
        }
      }
    : {};

  const config: Omit<E2ERuntimeConfig, 'diagnostics'> = {
    targetEnv,
    traceEnvironment,
    apiBaseUrl,
    frontendBaseUrl,
    identityResolution,
    credentials,
    sources: {
      envFilePath,
      targetEnv: targetSource,
      credentials: credentialSources
    }
  };

  return {
    ...config,
    diagnostics: buildE2ERuntimeDiagnostics(config)
  };
}

export function buildE2ERuntimeDiagnostics(
  config: Omit<E2ERuntimeConfig, 'diagnostics'>
): E2ERuntimeDiagnostics {
  return {
    targetEnv: config.targetEnv,
    traceEnvironment: config.traceEnvironment,
    envFile: path.basename(config.sources.envFilePath),
    apiBaseUrl: config.apiBaseUrl,
    frontendBaseUrl: config.frontendBaseUrl,
    identityResolution: config.identityResolution,
    credentialKeys: credentialDiagnostics(config),
    credentials: credentialDiagnosticsPayload(config),
    legacyCredentialKeysRejected: LEGACY_E2E_CREDENTIAL_KEYS,
    forbiddenCredentialKeysRejected: FORBIDDEN_NON_PRODUCTION_E2E_CREDENTIAL_KEYS,
    sandboxAccountsCreatedByTrace: true
  };
}

export function redactForE2EReport<T>(value: T): T {
  return redactValue(value, '') as T;
}

function resolveEnvFilePath(options: {
  repoRoot: string;
  targetEnv: E2ETargetEnvironment;
  explicitPath?: string;
}): string {
  const envFilePath = options.explicitPath
    ? path.resolve(options.repoRoot, options.explicitPath)
    : defaultEnvFilePath(options.repoRoot, options.targetEnv);
  if (!fs.existsSync(envFilePath)) {
    throw new E2EConfigError(
      'e2e_env_file_missing',
      'E2E runtime env file is missing',
      { envFile: path.basename(envFilePath), targetEnv: options.targetEnv }
    );
  }
  return envFilePath;
}

function defaultEnvFilePath(repoRoot: string, targetEnv: E2ETargetEnvironment): string {
  if (isLocalSandboxTarget(targetEnv)) {
    return path.join(repoRoot, 'env', 'local', 'flutter.web.env');
  }
  if (targetEnv === 'production') {
    return path.join(repoRoot, 'backend', '.env.production');
  }
  return path.join(repoRoot, 'backend', '.env.staging');
}

function readEnvFile(envFilePath: string): EnvMap {
  const contents = fs.readFileSync(envFilePath, 'utf8');
  return parseDotenv(contents);
}

function mergeRuntimeEnv(fileEnv: EnvMap, processEnv: EnvMap): EnvMap {
  const merged: EnvMap = { ...fileEnv };
  for (const key of [
    ...PRODUCTION_E2E_CREDENTIAL_KEYS,
    ...FORBIDDEN_NON_PRODUCTION_E2E_CREDENTIAL_KEYS,
    ...URL_KEYS,
    ...PROCESS_ENV_CONTROL_KEYS
  ]) {
    if (nonEmpty(processEnv[key])) merged[key] = processEnv[key];
  }
  for (const key of LEGACY_E2E_CREDENTIAL_KEYS) {
    if (nonEmpty(processEnv[key])) merged[key] = processEnv[key];
  }
  return merged;
}

async function resolveRuntimeUrls(options: {
  targetEnv: E2ETargetEnvironment;
  apiBaseUrl: string;
  frontendBaseUrl: string;
  processEnv: EnvMap;
  canonicalLocalHostAvailable: CanonicalLocalHostAvailability;
}): Promise<{ apiBaseUrl: string; frontendBaseUrl: string }> {
  if (options.targetEnv !== 'local_sandbox') {
    return {
      apiBaseUrl: options.apiBaseUrl,
      frontendBaseUrl: options.frontendBaseUrl
    };
  }

  const apiUrl = new URL(options.apiBaseUrl);
  const frontendUrl = new URL(options.frontendBaseUrl);
  const apiIsExplicit = nonEmpty(options.processEnv.API_BASE_URL);
  const frontendIsExplicit = (
    nonEmpty(options.processEnv.FRONTEND_BASE_URL) ||
    nonEmpty(options.processEnv.FRONTEND_URL)
  );
  const hostsToCheck = uniqueStrings([
    !apiIsExplicit && isCanonicalLocalSandboxHost(apiUrl.hostname)
      ? apiUrl.hostname
      : undefined,
    !frontendIsExplicit && isCanonicalLocalSandboxHost(frontendUrl.hostname)
      ? frontendUrl.hostname
      : undefined
  ]);

  if (hostsToCheck.length === 0) {
    return {
      apiBaseUrl: options.apiBaseUrl,
      frontendBaseUrl: options.frontendBaseUrl
    };
  }

  const availability = await Promise.all(
    hostsToCheck.map((hostname) => canonicalLocalHostIsAvailable(
      options.canonicalLocalHostAvailable,
      hostname
    ))
  );
  if (availability.every(Boolean)) {
    return {
      apiBaseUrl: options.apiBaseUrl,
      frontendBaseUrl: options.frontendBaseUrl
    };
  }

  return {
    apiBaseUrl: apiIsExplicit
      ? options.apiBaseUrl
      : LOCAL_SANDBOX_LOOPBACK_API_BASE_URL,
    frontendBaseUrl: frontendIsExplicit
      ? options.frontendBaseUrl
      : LOCAL_SANDBOX_LOOPBACK_FRONTEND_BASE_URL
  };
}

async function canonicalLocalHostIsAvailable(
  availability: CanonicalLocalHostAvailability,
  hostname: string
): Promise<boolean> {
  try {
    return await availability(hostname);
  } catch {
    return false;
  }
}

async function defaultCanonicalLocalHostAvailable(hostname: string): Promise<boolean> {
  try {
    await lookup(hostname);
    return true;
  } catch {
    return false;
  }
}

function isCanonicalLocalSandboxHost(hostname: string): boolean {
  const normalized = hostname.toLowerCase();
  return LOCAL_SANDBOX_CANONICAL_HOSTS.includes(
    normalized as (typeof LOCAL_SANDBOX_CANONICAL_HOSTS)[number]
  );
}

function uniqueStrings(values: Array<string | undefined>): string[] {
  return Array.from(new Set(values.filter(nonEmpty)));
}

function credentialSourceMap(
  fileEnv: EnvMap,
  processEnv: EnvMap
): E2ERuntimeConfig['sources']['credentials'] {
  return Object.fromEntries(
    [
      ...PRODUCTION_E2E_CREDENTIAL_KEYS,
      ...FORBIDDEN_NON_PRODUCTION_E2E_CREDENTIAL_KEYS
    ].map((key) => [
      key,
      nonEmpty(processEnv[key]) ? 'process-env' : 'env-file'
    ])
  ) as E2ERuntimeConfig['sources']['credentials'];
}

function normalizeTargetEnvironment(raw: string | undefined): E2ETargetEnvironment {
  const normalized = String(raw ?? '').trim().toLowerCase();
  if (E2E_TARGET_ENVIRONMENTS.includes(normalized as E2ETargetEnvironment)) {
    return normalized as E2ETargetEnvironment;
  }
  throw new E2EConfigError(
    'e2e_target_env_required',
    'AVELI_E2E_TARGET_ENV must be explicitly set to a supported acceptance environment'
  );
}

function rejectLegacyCredentials(fileEnv: EnvMap, processEnv: EnvMap): void {
  const present = LEGACY_E2E_CREDENTIAL_KEYS.filter(
    (key) => nonEmpty(fileEnv[key]) || nonEmpty(processEnv[key])
  );
  if (present.length > 0) {
    throw new E2EConfigError(
      'legacy_e2e_credentials_rejected',
      `Legacy E2E credential keys are forbidden: ${present.join(', ')}`,
      { legacyKeys: present }
    );
  }
}

function rejectForbiddenNonProductionCredentials(fileEnv: EnvMap, processEnv: EnvMap): void {
  const present = FORBIDDEN_NON_PRODUCTION_E2E_CREDENTIAL_KEYS.filter(
    (key) => nonEmpty(fileEnv[key]) || nonEmpty(processEnv[key])
  );
  if (present.length > 0) {
    throw new E2EConfigError(
      'non_production_e2e_credentials_rejected',
      `Non-production acceptance must create trace-owned synthetic identities: ${present.join(', ')}`,
      { forbiddenKeys: present }
    );
  }
}

function rejectProductionAdminCredentials(fileEnv: EnvMap, processEnv: EnvMap): void {
  const present = ['E2E_ADMIN_LOGIN', 'E2E_ADMIN_PASSWORD'].filter(
    (key) => nonEmpty(fileEnv[key]) || nonEmpty(processEnv[key])
  );
  if (present.length > 0) {
    throw new E2EConfigError(
      'production_admin_credentials_rejected',
      `Production acceptance uses canonical teacher/learner E2E identities, not admin setup credentials: ${present.join(', ')}`,
      { forbiddenKeys: present }
    );
  }
}

function rejectLegacyFallbackRequests(env: EnvMap): void {
  const fallbackValues = [
    env.AVELI_E2E_CREDENTIAL_FALLBACK,
    env.E2E_CREDENTIAL_FALLBACK
  ]
    .filter(nonEmpty)
    .map((value) => String(value).toUpperCase());
  const requested = fallbackValues.some(
    (value) => value.includes('E2E_EMAIL') || value.includes('E2E_PASSWORD') || value.includes('LEGACY')
  );
  if (requested) {
    throw new E2EConfigError(
      'legacy_e2e_fallback_rejected',
      'Legacy E2E credential fallback is forbidden'
    );
  }
}

function validateTargetUrlAlignment(
  targetEnv: E2ETargetEnvironment,
  apiBaseUrl: string,
  frontendBaseUrl: string
): void {
  const api = new URL(apiBaseUrl);
  const frontend = new URL(frontendBaseUrl);
  if (isLocalSandboxTarget(targetEnv)) {
    if (!isSandboxHost(api.hostname) || !isSandboxHost(frontend.hostname)) {
      throw new E2EConfigError(
        'e2e_target_url_alignment_failed',
        'Local sandbox E2E target requires local or aveli.local API and frontend hosts',
        { targetEnv }
      );
    }
    return;
  }
  if (api.protocol !== 'https:' || frontend.protocol !== 'https:') {
    throw new E2EConfigError(
      'e2e_target_url_alignment_failed',
      'Non-local E2E targets require HTTPS API and frontend URLs',
      { targetEnv }
    );
  }
  if (isLocalHost(api.hostname) || isLocalHost(frontend.hostname)) {
    throw new E2EConfigError(
      'e2e_target_url_alignment_failed',
      'Non-local E2E targets must not use localhost URLs',
      { targetEnv }
    );
  }
}

function isProductionTarget(targetEnv: E2ETargetEnvironment): targetEnv is 'production' {
  return targetEnv === 'production';
}

function isLocalSandboxTarget(targetEnv: E2ETargetEnvironment): boolean {
  return targetEnv === 'local_sandbox' || targetEnv === 'sandbox';
}

function traceEnvironmentForTarget(targetEnv: E2ETargetEnvironment): E2ETraceEnvironment {
  if (isLocalSandboxTarget(targetEnv)) return 'local';
  if (targetEnv === 'production') return 'production';
  return 'staging';
}

function identityResolutionForTarget(targetEnv: E2ETargetEnvironment): E2EIdentityResolution {
  if (isProductionTarget(targetEnv)) {
    return {
      kind: 'canonical_production_e2e',
      environmentClass: 'production',
      setupBoundary: 'production_e2e_identity',
      traceOwnedIdentitiesRequired: false,
      cleanupRequired: false
    };
  }
  return {
    kind: 'synthetic_trace_owned',
    environmentClass: targetEnv,
    setupBoundary: isLocalSandboxTarget(targetEnv)
      ? 'local_sandbox_trace_setup'
      : 'staging_trace_setup',
    traceOwnedIdentitiesRequired: true,
    cleanupRequired: true
  };
}

function credentialDiagnostics(
  config: Omit<E2ERuntimeConfig, 'diagnostics'>
): E2ERuntimeDiagnostics['credentialKeys'] {
  if (config.identityResolution.kind !== 'canonical_production_e2e') return {};
  return Object.fromEntries(
    PRODUCTION_E2E_CREDENTIAL_KEYS.map((key) => [
      key,
      { present: true, source: config.sources.credentials[key] }
    ])
  );
}

function credentialDiagnosticsPayload(
  config: Omit<E2ERuntimeConfig, 'diagnostics'>
): E2ERuntimeDiagnostics['credentials'] {
  if (config.identityResolution.kind === 'synthetic_trace_owned') {
    return { syntheticTraceOwned: true };
  }
  const production = config.credentials.production;
  if (!production) return {};
  return {
    production: {
      teacher: {
        login: maskIdentity(production.teacher.login),
        password: '[REDACTED]'
      },
      learner: {
        login: maskIdentity(production.learner.login),
        password: '[REDACTED]'
      }
    }
  };
}

function isSandboxHost(hostname: string): boolean {
  const normalized = hostname.toLowerCase();
  return isLocalHost(normalized) || normalized.endsWith('.aveli.local');
}

function normalizeUrl(raw: string | undefined, key: string): string {
  const value = requiredValue(raw, key);
  let url: URL;
  try {
    url = new URL(value);
  } catch (error) {
    throw new E2EConfigError('invalid_e2e_url', `${key} must be a valid URL`, { key });
  }
  if (!['http:', 'https:'].includes(url.protocol)) {
    throw new E2EConfigError('invalid_e2e_url', `${key} must use HTTP or HTTPS`, { key });
  }
  return url.toString().replace(/\/$/, '');
}

function isLocalHost(hostname: string): boolean {
  const normalized = hostname.toLowerCase();
  return normalized === 'localhost' || normalized === '127.0.0.1' || normalized === '::1';
}

function requiredValue(value: string | undefined, key: string): string {
  if (!nonEmpty(value)) {
    throw new E2EConfigError('missing_e2e_config_keys', `Missing required E2E runtime config key: ${key}`, { key });
  }
  return String(value).trim();
}

function nonEmpty(value: string | undefined): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function maskIdentity(value: string): string {
  const trimmed = value.trim();
  const at = trimmed.indexOf('@');
  if (at > 0) {
    const local = trimmed.slice(0, at);
    const domain = trimmed.slice(at + 1);
    return `${local.slice(0, 2)}***@${domain.replace(/^[^.]+/, '***')}`;
  }
  return `${trimmed.slice(0, 2)}***`;
}

function redactValue(value: unknown, key: string): unknown {
  if (isSensitiveKey(key)) return '[REDACTED]';
  if (typeof value === 'string') {
    if (looksLikeSignedUrl(value)) return '[REDACTED_URL]';
    return value;
  }
  if (Array.isArray(value)) return value.map((item) => redactValue(item, key));
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([childKey, childValue]) => [
        childKey,
        redactValue(childValue, childKey)
      ])
    );
  }
  return value;
}

function isSensitiveKey(key: string): boolean {
  const normalized = key.replace(/[^a-z0-9]/gi, '').toLowerCase();
  return [
    'password',
    'token',
    'cookie',
    'authorization',
    'secret',
    'signedurl',
    'uploadurl',
    'uploadheaders',
    'headers',
    'storagepath',
    'storagebucket',
    'objectpath',
    'originalobjectpath',
    'playbackobjectpath',
    'bucket'
  ].some((fragment) => normalized.includes(fragment));
}

function looksLikeSignedUrl(value: string): boolean {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return false;
  }
  const signedParams = [
    'token',
    'signature',
    'x-amz-signature',
    'x-amz-credential',
    'x-amz-security-token',
    'x-goog-signature',
    'expires',
    'policy'
  ];
  for (const key of url.searchParams.keys()) {
    if (signedParams.includes(key.toLowerCase())) return true;
  }
  return /\/storage\/v1\/object\//i.test(url.pathname);
}

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test, expect } from '@playwright/test';
import {
  E2EConfigError,
  loadE2ERuntimeConfig,
  redactForE2EReport
} from './support/e2eRuntimeConfig';

const canonicalSandboxEnv = `
APP_ENV=sandbox
API_BASE_URL=http://127.0.0.1:8080
FRONTEND_BASE_URL=http://localhost:3000
FRONTEND_URL=http://localhost:3000
`;

const canonicalLocalHostnameSandboxEnv = `
APP_ENV=sandbox
API_BASE_URL=http://api.aveli.local:8080
FRONTEND_BASE_URL=http://app.aveli.local:3000
FRONTEND_URL=http://app.aveli.local:3000
`;

const canonicalLocalHostnameStagingEnv = `
APP_ENV=staging
API_BASE_URL=https://api.aveli.local:8443
FRONTEND_BASE_URL=https://app.aveli.local:3443
`;

const canonicalProductionEnv = `
APP_ENV=production
API_BASE_URL=https://example.invalid
FRONTEND_BASE_URL=https://example.invalid
E2E_TEACHER_LOGIN=teacher.production@example.test
E2E_TEACHER_PASSWORD=teacher-production-password
E2E_LEARNER_LOGIN=learner.production@example.test
E2E_LEARNER_PASSWORD=learner-production-password
`;

const canonicalLocalHostnameProductionEnv = `
APP_ENV=production
API_BASE_URL=https://api.aveli.local:8443
FRONTEND_BASE_URL=https://app.aveli.local:3443
E2E_TEACHER_LOGIN=teacher.production@example.test
E2E_TEACHER_PASSWORD=teacher-production-password
E2E_LEARNER_LOGIN=learner.production@example.test
E2E_LEARNER_PASSWORD=learner-production-password
`;

test.describe('deterministic E2E runtime config contract', () => {
  const tempDirs: string[] = [];

  test.afterEach(() => {
    for (const dir of tempDirs.splice(0)) {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });

  test('loads local_sandbox without E2E_ADMIN credentials', async () => {
    const envFilePath = writeTempEnv(canonicalSandboxEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'local_sandbox',
      envFilePath,
      processEnv: {}
    });

    expect(config.targetEnv).toBe('local_sandbox');
    expect(config.traceEnvironment).toBe('local');
    expect(config.apiBaseUrl).toBe('http://127.0.0.1:8080');
    expect(config.frontendBaseUrl).toBe('http://localhost:3000');
    expect(config.identityResolution).toMatchObject({
      kind: 'synthetic_trace_owned',
      setupBoundary: 'local_sandbox_trace_setup',
      traceOwnedIdentitiesRequired: true,
      cleanupRequired: true
    });
    expect(config.credentials.production).toBeUndefined();
    expect(config.diagnostics.credentials.syntheticTraceOwned).toBe(true);
    expect(config.diagnostics.credentialKeys).toEqual({});
    expect(config.diagnostics.sandboxAccountsCreatedByTrace).toBe(true);
  });

  test('uses canonical local sandbox hostnames when they are available', async () => {
    const envFilePath = writeTempEnv(canonicalLocalHostnameSandboxEnv, tempDirs);
    const checkedHosts: string[] = [];
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'local_sandbox',
      envFilePath,
      processEnv: {},
      canonicalLocalHostAvailable: async (hostname) => {
        checkedHosts.push(hostname);
        return true;
      }
    });

    expect(config.apiBaseUrl).toBe('http://api.aveli.local:8080');
    expect(config.frontendBaseUrl).toBe('http://app.aveli.local:3000');
    expect(checkedHosts.sort()).toEqual(['api.aveli.local', 'app.aveli.local']);
  });

  test('uses loopback fallback when local sandbox hostnames are unavailable', async () => {
    const envFilePath = writeTempEnv(canonicalLocalHostnameSandboxEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'local_sandbox',
      envFilePath,
      processEnv: {},
      canonicalLocalHostAvailable: async () => false
    });

    expect(config.apiBaseUrl).toBe('http://127.0.0.1:8080');
    expect(config.frontendBaseUrl).toBe('http://127.0.0.1:3000');
  });

  test('preserves explicit local sandbox URL overrides when canonical hostnames are unavailable', async () => {
    const envFilePath = writeTempEnv(canonicalLocalHostnameSandboxEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'local_sandbox',
      envFilePath,
      processEnv: {
        API_BASE_URL: 'http://127.0.0.1:8082',
        FRONTEND_BASE_URL: 'http://localhost:3002'
      },
      canonicalLocalHostAvailable: async () => false
    });

    expect(config.apiBaseUrl).toBe('http://127.0.0.1:8082');
    expect(config.frontendBaseUrl).toBe('http://localhost:3002');
  });

  test('does not apply loopback fallback for staging targets', async () => {
    const envFilePath = writeTempEnv(canonicalLocalHostnameStagingEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'staging',
      envFilePath,
      processEnv: {},
      canonicalLocalHostAvailable: async () => false
    });

    expect(config.apiBaseUrl).toBe('https://api.aveli.local:8443');
    expect(config.frontendBaseUrl).toBe('https://app.aveli.local:3443');
  });

  for (const targetEnv of ['browser_validation', 'performance_acceptance'] as const) {
    test(`does not apply loopback fallback for ${targetEnv} targets`, async () => {
      const envFilePath = writeTempEnv(canonicalLocalHostnameStagingEnv, tempDirs);
      const config = await loadE2ERuntimeConfig({
        targetEnv,
        envFilePath,
        processEnv: {},
        canonicalLocalHostAvailable: async () => false
      });

      expect(config.apiBaseUrl).toBe('https://api.aveli.local:8443');
      expect(config.frontendBaseUrl).toBe('https://app.aveli.local:3443');
    });
  }

  test('does not apply loopback fallback for production targets', async () => {
    const envFilePath = writeTempEnv(canonicalLocalHostnameProductionEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'production',
      envFilePath,
      processEnv: {},
      canonicalLocalHostAvailable: async () => false
    });

    expect(config.apiBaseUrl).toBe('https://api.aveli.local:8443');
    expect(config.frontendBaseUrl).toBe('https://app.aveli.local:3443');
  });

  test('fails closed when local_sandbox includes E2E_ADMIN credentials', async () => {
    const envFilePath = writeTempEnv(
      `${canonicalSandboxEnv}\nE2E_ADMIN_LOGIN=admin.contract@example.test\n`,
      tempDirs
    );

    try {
      await loadE2ERuntimeConfig({ targetEnv: 'local_sandbox', envFilePath, processEnv: {} });
      throw new Error('expected E2E_ADMIN rejection');
    } catch (error) {
      expect(error).toBeInstanceOf(E2EConfigError);
      expect((error as E2EConfigError).code).toBe(
        'non_production_e2e_credentials_rejected'
      );
      expect(String(error)).toContain('E2E_ADMIN_LOGIN');
    }
  });

  test('rejects legacy E2E credential keys', async () => {
    const envFilePath = writeTempEnv(
      `${canonicalSandboxEnv}\nE2E_EMAIL=legacy@example.test\nE2E_PASSWORD=legacy-password\n`,
      tempDirs
    );

    try {
      await loadE2ERuntimeConfig({ targetEnv: 'local_sandbox', envFilePath, processEnv: {} });
      throw new Error('expected legacy credential rejection');
    } catch (error) {
      expect(error).toBeInstanceOf(E2EConfigError);
      expect((error as E2EConfigError).code).toBe('legacy_e2e_credentials_rejected');
      expect(String(error)).not.toContain('legacy-password');
    }
  });

  test('rejects pre-existing teacher and learner credentials for local_sandbox', async () => {
    const envFilePath = writeTempEnv(
      `${canonicalSandboxEnv}\nE2E_TEACHER_LOGIN=teacher@example.test\nE2E_LEARNER_PASSWORD=learner-password\n`,
      tempDirs
    );

    try {
      await loadE2ERuntimeConfig({ targetEnv: 'local_sandbox', envFilePath, processEnv: {} });
      throw new Error('expected pre-existing party credential rejection');
    } catch (error) {
      expect(error).toBeInstanceOf(E2EConfigError);
      expect((error as E2EConfigError).code).toBe(
        'non_production_e2e_credentials_rejected'
      );
      expect(String(error)).not.toContain('learner-password');
    }
  });

  test('production requires canonical production teacher and learner identities', async () => {
    const envFilePath = writeTempEnv(canonicalProductionEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'production',
      envFilePath,
      processEnv: {}
    });

    expect(config.identityResolution).toMatchObject({
      kind: 'canonical_production_e2e',
      setupBoundary: 'production_e2e_identity',
      traceOwnedIdentitiesRequired: false,
      cleanupRequired: false
    });
    expect(config.credentials.production?.teacher.login).toBe(
      'teacher.production@example.test'
    );
    expect(config.credentials.production?.learner.login).toBe(
      'learner.production@example.test'
    );
  });

  test('production fails closed without canonical production identities', async () => {
    const envFilePath = writeTempEnv(
      canonicalProductionEnv.replace(/^E2E_LEARNER_PASSWORD=.*$/m, ''),
      tempDirs
    );

    await expect(
      loadE2ERuntimeConfig({ targetEnv: 'production', envFilePath, processEnv: {} })
    ).rejects.toThrow(/E2E_LEARNER_PASSWORD/);
  });

  test('unknown and mixed environments fail closed', async () => {
    const envFilePath = writeTempEnv(canonicalSandboxEnv, tempDirs);

    await expect(
      loadE2ERuntimeConfig({ targetEnv: 'unknown', envFilePath, processEnv: {} })
    ).rejects.toThrow(E2EConfigError);
    await expect(
      loadE2ERuntimeConfig({ targetEnv: 'mixed', envFilePath, processEnv: {} })
    ).rejects.toThrow(E2EConfigError);
  });

  test('rejects requested legacy fallback', async () => {
    const envFilePath = writeTempEnv(canonicalSandboxEnv, tempDirs);

    await expect(
      loadE2ERuntimeConfig({
        targetEnv: 'local_sandbox',
        envFilePath,
        processEnv: { AVELI_E2E_CREDENTIAL_FALLBACK: 'E2E_EMAIL' }
      })
    ).rejects.toThrow(/Legacy E2E credential fallback is forbidden/);
  });

  test('redacts passwords, tokens, cookies, signed URLs, upload headers, buckets, and storage paths', () => {
    const redacted = redactForE2EReport({
      password: 'plain-password',
      accessToken: 'access-token-value',
      cookies: ['session=secret-cookie'],
      signedUrl: 'https://storage.example.test/object/file.wav?X-Amz-Signature=sig-secret',
      uploadHeaders: { Authorization: 'Bearer secret-token' },
      storageBucket: 'course-media-private',
      storagePath: 'lessons/user-id/private-file.wav',
      apiBaseUrl: 'https://api.example.test'
    });

    const payload = JSON.stringify(redacted);
    expect(payload).not.toContain('plain-password');
    expect(payload).not.toContain('access-token-value');
    expect(payload).not.toContain('secret-cookie');
    expect(payload).not.toContain('sig-secret');
    expect(payload).not.toContain('Bearer secret-token');
    expect(payload).not.toContain('course-media-private');
    expect(payload).not.toContain('private-file.wav');
    expect(payload).toContain('https://api.example.test');
  });

  test('diagnostics do not include secret values', async () => {
    const envFilePath = writeTempEnv(canonicalProductionEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'production',
      envFilePath,
      processEnv: {}
    });

    const diagnostics = JSON.stringify(config.diagnostics);
    expect(diagnostics).not.toContain('teacher-production-password');
    expect(diagnostics).not.toContain('learner-production-password');
    expect(diagnostics).not.toContain('teacher.production@example.test');
    expect(diagnostics).not.toContain('learner.production@example.test');
    expect(diagnostics).toContain('[REDACTED]');
  });

  test('local_sandbox diagnostics do not include admin secrets', async () => {
    const envFilePath = writeTempEnv(canonicalSandboxEnv, tempDirs);
    const config = await loadE2ERuntimeConfig({
      targetEnv: 'local_sandbox',
      envFilePath,
      processEnv: {}
    });

    expect(config.diagnostics.credentialKeys).not.toHaveProperty('E2E_ADMIN_LOGIN');
    expect(config.diagnostics.credentialKeys).not.toHaveProperty('E2E_ADMIN_PASSWORD');
    expect(config.diagnostics.forbiddenCredentialKeysRejected).toContain(
      'E2E_ADMIN_LOGIN'
    );
    const diagnostics = JSON.stringify(config.diagnostics.credentials);
    expect(diagnostics).toContain('syntheticTraceOwned');
  });

  test('does not create browser storageState or token artifacts', async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aveli-e2e-contract-'));
    tempDirs.push(dir);
    const envFilePath = path.join(dir, 'contract.env');
    fs.writeFileSync(envFilePath, canonicalSandboxEnv, 'utf8');

    await loadE2ERuntimeConfig({ targetEnv: 'local_sandbox', envFilePath, processEnv: {} });

    const files = fs.readdirSync(dir).sort();
    expect(files).toEqual(['contract.env']);
    expect(files.some((file) => /storageState|token|cookie/i.test(file))).toBe(false);
  });
});

function writeTempEnv(contents: string, tempDirs: string[]): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aveli-e2e-contract-'));
  tempDirs.push(dir);
  const envFilePath = path.join(dir, 'contract.env');
  fs.writeFileSync(envFilePath, contents.trimStart(), 'utf8');
  return envFilePath;
}

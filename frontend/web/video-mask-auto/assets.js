import { ASSET_MANIFEST, CANDIDATE_VERSION } from './assets_manifest.js';

export { CANDIDATE_VERSION };

export async function verifiedAsset(name, { signal, fetcher = fetch } = {}) {
  const entry = ASSET_MANIFEST.files[name];
  if (!entry || !/^[a-f0-9]{64}$/.test(entry.sha256) ||
      !Number.isSafeInteger(entry.bytes) || entry.bytes <= 0) {
    throw new Error('automatic_mask_asset_unavailable');
  }
  const url = new URL(entry.url, self.location.origin);
  if (url.origin !== self.location.origin ||
      !url.pathname.startsWith(`/vendor/automatic-mask/${CANDIDATE_VERSION}/`) ||
      url.search || url.hash) throw new Error('automatic_mask_asset_origin');
  const response = await fetcher(url.href, { signal, credentials: 'same-origin', cache: 'force-cache' });
  if (!response.ok || response.redirected || /text\/html/i.test(response.headers.get('content-type') || '')) {
    throw new Error('automatic_mask_asset_response');
  }
  const data = await response.arrayBuffer();
  if (data.byteLength !== entry.bytes) throw new Error('automatic_mask_asset_size');
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  if (hash !== entry.sha256) throw new Error('automatic_mask_asset_hash');
  return { data, url: url.href };
}

export function validTrial(grant, now = Date.now()) {
  return !!grant && grant.candidateVersion === CANDIDATE_VERSION &&
    typeof grant.classroomId === 'string' && grant.classroomId.length > 0 &&
    Number.isSafeInteger(grant.expiresAtMs) && grant.expiresAtMs > now &&
    grant.expiresAtMs <= now + 300000;
}

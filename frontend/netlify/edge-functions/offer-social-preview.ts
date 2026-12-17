const CRAWLER_USER_AGENT_PATTERN =
  /(facebookexternalhit|facebot|linkedinbot|twitterbot|slackbot|discordbot|whatsapp|telegrambot|applebot)/i;
const DEFAULT_BACKEND_BASE_URL = '';

type EdgeContext = {
  next: () => Promise<Response> | Response;
};

type NetlifyGlobal = {
  env?: {
    get?: (name: string) => string | undefined;
  };
};

export function isCrawlerUserAgent(userAgent: string | null): boolean {
  return CRAWLER_USER_AGENT_PATTERN.test(userAgent ?? '');
}

export function extractSpecialOfferId(pathname: string): string | null {
  const segments = pathname.split('/').filter(Boolean);
  if (segments.length !== 2 || segments[0] !== 'offers') return null;
  try {
    const decoded = decodeURIComponent(segments[1]);
    return decoded.trim() ? decoded : null;
  } catch (_) {
    return null;
  }
}

export function backendBaseUrl(): string {
  const fromNetlify =
    readNetlifyEnv('FLUTTER_API_BASE_URL') ??
    readNetlifyEnv('API_BASE_URL') ??
    readNetlifyEnv('PUBLIC_BACKEND_BASE_URL') ??
    readNetlifyEnv('BACKEND_BASE_URL');
  return normalizeOrigin(fromNetlify) ?? DEFAULT_BACKEND_BASE_URL;
}

export function buildSocialPreviewBackendUrl(
  backendOrigin: string,
  specialOfferId: string
): string {
  const origin = normalizeOrigin(backendOrigin) ?? DEFAULT_BACKEND_BASE_URL;
  return `${origin}/api/social-previews/offers/${encodeURIComponent(
    specialOfferId
  )}`;
}

export default async function offerSocialPreview(
  request: Request,
  context: EdgeContext
): Promise<Response> {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return context.next();
  }

  const requestUrl = new URL(request.url);
  if (!isCrawlerUserAgent(request.headers.get('user-agent'))) {
    return context.next();
  }

  const specialOfferId = extractSpecialOfferId(requestUrl.pathname);
  if (specialOfferId === null) {
    return context.next();
  }

  const backend = backendBaseUrl();
  if (!backend) return context.next();
  const previewUrl = buildSocialPreviewBackendUrl(
    backend,
    specialOfferId
  );
  const backendResponse = await fetch(previewUrl, {
    method: request.method,
    headers: {
      Accept: 'text/html',
      'X-Aveli-Social-Preview': 'offer',
    },
  });
  const headers = new Headers(backendResponse.headers);
  headers.set('Vary', mergeVary(headers.get('Vary'), 'User-Agent'));
  return new Response(
    request.method === 'HEAD' ? null : backendResponse.body,
    {
      status: backendResponse.status,
      statusText: backendResponse.statusText,
      headers,
    }
  );
}

export const config = {
  path: '/offers/*',
  method: ['GET', 'HEAD'],
  onError: 'bypass',
};

function readNetlifyEnv(name: string): string | undefined {
  try {
    return (globalThis as { Netlify?: NetlifyGlobal }).Netlify?.env?.get?.(
      name
    );
  } catch (_) {
    return undefined;
  }
}

function normalizeOrigin(value: string | undefined): string | null {
  const raw = (value ?? '').trim();
  if (!raw) return null;
  try {
    const url = new URL(raw);
    if (!['https:', 'http:'].includes(url.protocol) || !url.host || url.username || url.password) return null;
    return `${url.protocol}//${url.host}`;
  } catch (_) {
    return null;
  }
}

function mergeVary(existing: string | null, value: string): string {
  const parts = new Set(
    (existing ?? '')
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
  );
  parts.add(value);
  return Array.from(parts).join(', ');
}

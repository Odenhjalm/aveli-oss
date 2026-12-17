import { test, expect } from '@playwright/test';
import offerSocialPreview, {
  buildSocialPreviewBackendUrl,
  extractSpecialOfferId,
  isCrawlerUserAgent
} from '../frontend/netlify/edge-functions/offer-social-preview';

test.describe('offer social preview edge function', () => {
  const originalFetch = globalThis.fetch;
  const originalNetlify = (globalThis as { Netlify?: unknown }).Netlify;

  test.afterEach(() => {
    globalThis.fetch = originalFetch;
    (globalThis as { Netlify?: unknown }).Netlify = originalNetlify;
  });

  test('crawler UA receives backend HTML without forwarding offer_link', async () => {
    let fetchedUrl: string | undefined;
    let fetchedAccept: string | undefined;
    (globalThis as { Netlify?: unknown }).Netlify = {
      env: {
        get: (name: string) =>
          name === 'FLUTTER_API_BASE_URL'
            ? 'https://backend.test/ignored-path'
            : undefined
      }
    };
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      fetchedUrl = String(input);
      fetchedAccept = String((init?.headers as Record<string, string>).Accept);
      return new Response(
        '<!doctype html><meta property="og:url" content="https://app.test/offers/offer-1">',
        {
          status: 200,
          headers: { 'content-type': 'text/html; charset=utf-8' }
        }
      );
    }) as typeof fetch;

    const response = await offerSocialPreview(
      new Request('https://app.test/offers/offer-1?offer_link=opaque', {
        headers: { 'user-agent': 'facebookexternalhit/1.1' }
      }),
      {
        next: () => {
          throw new Error('crawler should not continue to Flutter');
        }
      }
    );

    expect(response.status).toBe(200);
    expect(await response.text()).toContain('og:url');
    expect(fetchedUrl).toBe(
      'https://backend.test/api/social-previews/offers/offer-1'
    );
    expect(fetchedUrl).not.toContain('offer_link');
    expect(fetchedAccept).toBe('text/html');
  });

  test('normal browser UA continues to Flutter route behavior', async () => {
    let nextCalled = false;
    globalThis.fetch = (async () => {
      throw new Error('browser traffic should not fetch preview HTML');
    }) as typeof fetch;

    const response = await offerSocialPreview(
      new Request('https://app.test/offers/offer-1?offer_link=opaque', {
        headers: {
          'user-agent':
            'Mozilla/5.0 AppleWebKit/537.36 Chrome/124.0 Safari/537.36'
        }
      }),
      {
        next: () => {
          nextCalled = true;
          return new Response('flutter shell');
        }
      }
    );

    expect(nextCalled).toBe(true);
    expect(await response.text()).toBe('flutter shell');
  });

  test('helper contract strips query identity and recognizes required crawlers', () => {
    expect(extractSpecialOfferId('/offers/offer-1')).toBe('offer-1');
    expect(buildSocialPreviewBackendUrl('https://backend.test/path', 'offer-1')).toBe(
      'https://backend.test/api/social-previews/offers/offer-1'
    );
    for (const userAgent of [
      'facebookexternalhit/1.1',
      'Facebot',
      'LinkedInBot/1.0',
      'Twitterbot/1.0',
      'Slackbot-LinkExpanding 1.0',
      'Discordbot/2.0',
      'WhatsApp/2.0',
      'TelegramBot',
      'Applebot'
    ]) {
      expect(isCrawlerUserAgent(userAgent)).toBe(true);
    }
  });
});

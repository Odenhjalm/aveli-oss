import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/consent/anonymous_consent_counter.dart';
import 'package:aveli/core/consent/consent_service.dart';

void main() {
  late String netlifyToml;

  setUp(() {
    netlifyToml = File('test/fixtures/web_contract/routing.toml').readAsStringSync();
  });

  String withoutComments(String source) => source
      .replaceAll(RegExp(r'/\*[\s\S]*?\*/'), '')
      .replaceAll(RegExp(r'//[^\n]*'), '');

  String declarationFor(String source, String functionName) {
    final blocks = source.split('[[edge_functions]]');
    final match = blocks.firstWhere(
      (block) => block.contains('function = "$functionName"'),
      orElse: () => '',
    );
    expect(
      match,
      isNotEmpty,
      reason:
          'the sample routing profile must register the $functionName edge function; '
          'without a registration it never runs',
    );
    return match
        .split(RegExp(r'\n\s*\n'))
        .first
        .replaceAll(RegExp(r'\s+'), ' ');
  }

  String counterSource() => File(
    'netlify/edge-functions/anonymous-consent-counter.ts',
  ).readAsStringSync();

  String readerSource() => File(
    'netlify/edge-functions/anonymous-consent-counter-read.ts',
  ).readAsStringSync();

  group('the declaration', () {
    test('the counter is registered on one exact path, never a pattern', () {
      final declaration = declarationFor(
        netlifyToml,
        'anonymous-consent-counter',
      );
      expect(declaration, contains('path = "/_aveli/consent-count"'));
      expect(
        declaration,
        isNot(contains('*')),
        reason:
            'an exact path is the whole argument for why no asset, no route '
            'and no wildcard can land on this endpoint. A pattern would put it '
            'in front of requests nobody has reasoned about.',
      );
    });

    test('the read path is registered on its own exact path', () {
      final declaration = declarationFor(
        netlifyToml,
        'anonymous-consent-counter-read',
      );
      expect(declaration, contains('path = "/_aveli/consent-summary"'));
      expect(declaration, isNot(contains('*')));
    });

    test('neither is configured for caching', () {
      for (final function in <String>[
        'anonymous-consent-counter',
        'anonymous-consent-counter-read',
      ]) {
        expect(declarationFor(netlifyToml, function), isNot(contains('cache')));
      }
    });

    test('the arrival counter still excludes the whole /_aveli/ namespace', () {
      expect(
        declarationFor(netlifyToml, 'arrival-counter'),
        contains('"/_aveli/*"'),
        reason:
            'the two instruments must stay separate at the declaration, not '
            'merely in the code',
      );
    });

    test('the SPA catch-all and the index.html cache rule are untouched', () {
      expect(netlifyToml, contains('from = "/*"'));
      expect(netlifyToml, contains('to = "/index.html"'));
      expect(
        netlifyToml,
        contains('Cache-Control = "no-cache, no-store, must-revalidate"'),
      );
    });
  });

  group('the two ends agree on one spelling', () {
    test('the client posts to the path the sample routing profile declares', () {
      expect(anonymousConsentCounterPath, '/_aveli/consent-count');
      expect(
        declarationFor(netlifyToml, 'anonymous-consent-counter'),
        contains('path = "$anonymousConsentCounterPath"'),
        reason:
            'a client that posts somewhere the declaration does not answer '
            'measures nothing, silently, which is the exact failure this whole '
            'chain exists to make impossible',
      );
    });

    test('the edge function names the same path as the client', () {
      expect(
        withoutComments(counterSource()),
        contains(
          "ANONYMOUS_CONSENT_COUNTER_PATH = '$anonymousConsentCounterPath'",
        ),
      );
    });

    test('the version bound is above the version the app actually sends', () {
      final match = RegExp(
        r'MAX_CONSENT_VERSION\s*=\s*(\d+)',
      ).firstMatch(withoutComments(counterSource()));
      expect(match, isNotNull);
      final bound = int.parse(match!.group(1)!);
      expect(
        bound,
        greaterThanOrEqualTo(ConsentService.consentVersion),
        reason:
            'ConsentService.consentVersion is ${ConsentService.consentVersion} '
            'and the edge function refuses anything above $bound. Raise '
            'MAX_CONSENT_VERSION in the same act that bumps the consent '
            'version.',
      );
    });
  });

  group('the counter may count, and may never identify', () {
    test('the only request header it reads is content-type', () {
      final code = withoutComments(counterSource());
      final reads = RegExp(r'headers\.get\(').allMatches(code).length;
      expect(
        reads,
        1,
        reason:
            'this file reads exactly one header. A second one is a new thing '
            'the counter can see about a visitor, and it has to be argued for '
            'rather than added.',
      );
      expect(code, contains("headers.get('content-type')"));
    });

    test('nothing that can single out a visitor is within reach', () {
      final code = withoutComments(counterSource());
      for (final forbidden in <String>[
        'user-agent',
        'referer',
        'x-nf-client-connection-ip',
        'context.ip',
        'context.geo',
        'context.cookies',
        'Set-Cookie',
        'set-cookie',
        'request.url',
        'searchParams',
        'crypto',
        'Math.random',
      ]) {
        expect(
          code,
          isNot(contains(forbidden)),
          reason:
              '$forbidden would put something that can single out a visitor, '
              'or mint a per-visitor token, inside a counter whose whole '
              'licence to exist is that it cannot tell two answers from one '
              'visitor from one answer each from two',
        );
      }
      expect(
        code.toLowerCase(),
        isNot(contains('cookie')),
        reason: 'no cookie is read and none is set',
      );
    });

    test('nothing is recorded finer than the UTC day', () {
      final code = withoutComments(counterSource());
      expect(code, contains('toISOString().slice(0, 10)'));
      for (final forbidden in <String>[
        'getHours',
        'getMinutes',
        'getSeconds',
        'getTime()',
        'toTimeString',
        'toLocaleString',
        'performance.now',
      ]) {
        expect(
          code,
          isNot(contains(forbidden)),
          reason:
              'a record finer than the day would let a consent answer be '
              'correlated with an arrival row by time, which would reconstruct '
              'exactly the link both counters exist to avoid',
        );
      }
    });

    test('the counter never contacts Meta', () {
      for (final source in <String>[counterSource(), readerSource()]) {
        final code = withoutComments(source).toLowerCase();
        for (final forbidden in <String>[
          'facebook',
          'fbevents',
          'graph.',
          'fbq',
          'conversions',
          '_fbp',
          '_fbc',
        ]) {
          expect(
            code,
            isNot(contains(forbidden)),
            reason:
                'this counter is independent of the pixel chain; it has no '
                'outbound call to Meta, ever, and adds no matching key to '
                'MPI-F / DP-MPI-111',
          );
        }
      }
    });

    test('the read path holds its own secret, never the arrival counter\'s', () {
      final reader = withoutComments(readerSource());
      expect(reader, contains("'AVELI_ANONYMOUS_CONSENT_COUNTER_READ_TOKEN'"));
      for (final source in <String>[counterSource(), readerSource()]) {
        expect(
          withoutComments(source),
          isNot(contains('AVELI_ARRIVAL_COUNTER_READ_TOKEN')),
          reason:
              'two instruments that must never be joined should not be opened '
              'by one key',
        );
      }
    });

    test('the read path names its population in the response it returns', () {
      final reader = withoutComments(readerSource());
      expect(reader, contains("POPULATION = 'visitors_without_an_account'"));
      expect(reader, contains('population_note'));
      expect(reader, contains('tamper_note'));
    });
  });

  group('the browser hands the endpoint nothing about the visitor', () {
    late String bridge;

    setUp(() {
      bridge = withoutComments(
        File(
          'lib/core/consent/anonymous_consent_counter_web.dart',
        ).readAsStringSync(),
      );
    });

    test('no cookie is sent, not even same-origin', () {
      expect(bridge, contains("'credentials': 'omit'"));
      expect(
        bridge,
        isNot(contains('HttpRequest')),
        reason:
            'XMLHttpRequest cannot omit same-origin cookies; this seam must '
            'not regress to it',
      );
      expect(bridge, isNot(contains('withCredentials')));
    });

    test('no Referer is sent', () {
      expect(bridge, contains("'referrerPolicy': 'no-referrer'"));
    });

    test('the answer is never waited for', () {
      expect(bridge, isNot(contains('await ')));
      expect(bridge, isNot(contains('async ')));
      expect(bridge, contains('void postAnonymousConsentCount('));
    });

    test('the request carries the two values and nothing else', () {
      expect(bridge, contains("'choice': choice"));
      expect(bridge, contains("'consent_version': consentVersion"));
      for (final forbidden in <String>[
        'document.cookie',
        'localStorage',
        'sessionStorage',
        'navigator.userAgent',
        'window.location',
        'Random',
        'Uuid',
      ]) {
        expect(bridge, isNot(contains(forbidden)));
      }
    });
  });

  group('Consent transfer and measurement boundaries', () {
    late String consentService;

    setUp(() {
      consentService = File(
        'lib/core/consent/consent_service.dart',
      ).readAsStringSync();
    });

    test('adoptAccount still migrates a device answer as a non-decision', () {
      expect(
        consentService,
        contains('await _persistChoice(resolved, isDecision: false);'),
        reason:
            'Creating an account must not record a visitor choice as a new decision.',
      );
    });

    test('the ledger is still written only for a signed-in account', () {
      final sync = withoutComments(
        File('lib/core/consent/consent_decision_sync.dart').readAsStringSync(),
      );
      expect(
        sync,
        contains('if (_disposed || _busy || _account == null) return;'),
      );
      expect(sync, contains('final account = _account!;'));
      expect(sync, contains('if (!decision.recorded && recorder != null) {'));
    });

    test('the anonymous counter runs only when there is no account', () {
      expect(
        withoutComments(consentService),
        contains('if (anonymousCounter != null && accountId == null) {'),
        reason:
            'the two conditions are mutually exclusive, so exactly one of the '
            'two instruments can run for any one decision',
      );
    });

    test('the tracking pixel remains in the page and outside both counter functions', () {
      final indexHtml = File('web/index.html').readAsStringSync();
      expect(indexHtml, contains('window.__AVELI_PIXEL'));
      for (final source in <String>[counterSource(), readerSource()]) {
        expect(source, isNot(contains('__AVELI_PIXEL')));
      }
    });
  });
}

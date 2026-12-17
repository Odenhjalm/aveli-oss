import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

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
    return match.split(RegExp(r'\n\s*\n')).first.replaceAll(RegExp(r'\s+'), ' ');
  }

  group('the arrival counter declaration', () {
    test('runs on every document path', () {
      final declaration = declarationFor(netlifyToml, 'arrival-counter');
      expect(
        declaration,
        contains('path = "/*"'),
        reason:
            'a narrower allow-list would silently miss whichever route the ad '
            'flight actually lands on, and a silent zero is exactly the '
            'failure this counter exists to rule out',
      );
    });

    test('cannot be reached by any request whose last segment has a dot', () {
      final declaration = declarationFor(netlifyToml, 'arrival-counter');
      expect(
        declaration,
        contains(r"'/(.*\..*)'"),
        reason:
            'this URLPattern regex group is the whole structural argument: '
            'main.dart.js, canvaskit/*.wasm, the .ttf fonts and every other '
            'published file carries a dot in its last segment, so none of them '
            'can reach the function. Verified 2026-09-15 against the built '
            'artifact in the Netlify edge runtime: 0 of 73 published files '
            'invoked it.',
      );
    });

    test('cannot be reached by the dot-less exceptions either', () {
      final declaration = declarationFor(netlifyToml, 'arrival-counter');
      for (final excluded in <String>[
        '"/assets/*"', // assets/NOTICES is the one published file with no dot
        '"/api/*"', // the backend proxy; not a document and very high volume
        '"/_aveli/*"', // the counter's own read path
        '"/_headers"',
        '"/_redirects"',
      ]) {
        expect(
          declaration,
          contains(excluded),
          reason: '$excluded is not a document request and must not start an '
              'isolate',
        );
      }
    });

    test('is never configured for caching', () {
      final declaration = declarationFor(netlifyToml, 'arrival-counter');
      expect(declaration, isNot(contains('cache')));
    });

    test('the SPA catch-all and the index.html cache rule are untouched', () {
      expect(netlifyToml, contains('from = "/*"'));
      expect(netlifyToml, contains('to = "/index.html"'));
      expect(
        netlifyToml,
        contains('Cache-Control = "no-cache, no-store, must-revalidate"'),
      );
    });

    test('the read path is registered on its own narrow path', () {
      final declaration = declarationFor(netlifyToml, 'arrival-counter-read');
      expect(declaration, contains('path = "/_aveli/arrivals"'));
    });
  });

  group('what the build publishes', () {
    test('every published file is excluded by the declaration', () {
      final webDir = Directory('build/web');
      if (!webDir.existsSync()) {
        markTestSkipped(
          'build/web is absent — run `flutter build web` to check the '
          'arrival counter exclusion against the real artifact',
        );
        return;
      }

      final leaks = <String>[];
      for (final entity in webDir.listSync(recursive: true)) {
        if (entity is! File) continue;
        final relative =
            entity.path.substring(webDir.path.length + 1).replaceAll(r'\', '/');
        final lastSegment = relative.split('/').last;
        final excluded = lastSegment.contains('.') ||
            relative.startsWith('assets/') ||
            relative == '_headers' ||
            relative == '_redirects';
        if (!excluded) leaks.add(relative);
      }

      expect(
        leaks,
        isEmpty,
        reason:
            'these published files have no dot in their last segment and sit '
            'outside every excluded prefix, so a request for them would start '
            'the arrival counter isolate. Either exclude them in the sample routing profile '
            'or stop publishing them.',
      );
    });
  });

  group('the counter may count, and may never identify', () {
    late String counterSource;
    late String counterCode;

    setUp(() {
      counterSource =
          File('netlify/edge-functions/arrival-counter.ts').readAsStringSync();
      counterCode = withoutComments(counterSource);
    });

    test('the fbclid value is never read', () {
      expect(
        counterCode,
        contains("has('fbclid')"),
        reason: 'the counter must test for presence',
      );
      expect(
        counterCode,
        isNot(contains("get('fbclid')")),
        reason: 'reading the value is forbidden — it is personal data',
      );
      expect(counterCode, isNot(contains('get("fbclid")')));
    });

    test('nothing about the visitor is reachable from the counter', () {
      for (final forbidden in <String>[
        'request.headers',
        'context.ip',
        'context.geo',
        'context.cookies',
        'user-agent',
        'referer',
        'Set-Cookie',
      ]) {
        expect(
          counterCode,
          isNot(contains(forbidden)),
          reason:
              '\$forbidden would put something that can single out a visitor '
              'within reach of a counter that runs before the consent banner',
        );
      }
    });

    test('the counter never contacts Meta', () {
      for (final forbidden in <String>[
        'facebook',
        'fbevents',
        'graph.',
        'fbq',
        'conversions',
      ]) {
        expect(
          counterCode.toLowerCase(),
          isNot(contains(forbidden)),
          reason: 'this counter is the measurement that is independent of the '
              'pixel chain; it has no outbound call to Meta, ever',
        );
      }
    });

    test('the counter never constructs or modifies a response', () {
      expect(
        counterCode,
        isNot(contains('new Response')),
        reason: 'returning a Response would end the request chain and drop the '
            'redirect the document depends on',
      );
      expect(
        counterCode,
        isNot(contains('context.next')),
        reason: 'the counter returns undefined so the chain continues '
            'untouched; reading the response is how a pass-through starts '
            'changing it',
      );
    });

    test('and the consent surface are not in the write set', () {
      expect(counterCode, isNot(contains('_fbp')));
      expect(counterCode, isNot(contains('_fbc')));
      expect(counterCode, isNot(contains('consent')));
    });
  });
}
